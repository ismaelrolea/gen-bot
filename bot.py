import discord
from discord import app_commands
from discord.ext import commands
import copy
import json
import os
import time
import traceback
from pathlib import Path
from aiohttp import web
import asyncio

# ============== CONFIG ==============
TOKEN = (os.getenv("DISCORD_TOKEN") or "").strip().strip('"').strip("'") or "PON_TU_TOKEN_AQUI"
GUILD_ID = None
STOCK_FILE = "stock.json"
CONFIG_FILE = "config.json"   # logs, restock, tiers, blacklist, servicios exclusivos
STATE_FILE = "state.json"     # último /gen de cada usuario (cooldowns)
REQUIRED_STATUS = "free gen .gg/robiware!!"
DEFAULT_COOLDOWN = 1800       # segundos; se cambia con /config cooldown
# ====================================

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.presences = True  # privilegiado: activar "Presence Intent" en el Developer Portal

gen_lock = None  # se crea en setup_hook, dentro del event loop


class GenBot(commands.Bot):
    async def setup_hook(self):
        global gen_lock
        gen_lock = asyncio.Lock()
        self.add_view(PanelView())  # el panel sigue funcionando tras reiniciar


bot = GenBot(command_prefix="!", intents=intents)
tree = bot.tree

# ============== PERSISTENCIA ==============
DEFAULT_CONFIG = {
    "log_channel": None,
    "restock_channel": None,
    "restock_ping_role": None,
    "default_cooldown": DEFAULT_COOLDOWN,
    "tiers": {},               # {"role_id": {"cooldown": segundos, "exclusive": bool}}
    "exclusive_services": [],  # servicios que solo pueden generar tiers con exclusive=True
    "blacklist": {},           # {"user_id": {"reason": str, "by": int, "at": int}}
}

def read_json(path, default):
    if not Path(path).exists():
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        print(f"Error leyendo {path}: {e}", flush=True)
        return default

def write_json(path, data):
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
    os.replace(tmp, path)

def load_stock():
    if not Path(STOCK_FILE).exists():
        data = {
            "Discord": [],
            "Paramount": [],
            "Steam": [],
            "Duolingo": [],
            "HBOMax": [],
            "Disney+": [],
            "AppleTV": [],
            "Nitradas": [],
            "Netflix": [],
            "Capcut": []
        }
        save_stock(data)
        return data
    with open(STOCK_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def save_stock(data):
    write_json(STOCK_FILE, data)

def load_config():
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    stored = read_json(CONFIG_FILE, {})
    if isinstance(stored, dict):
        cfg.update(stored)
    return cfg

def save_config(cfg):
    write_json(CONFIG_FILE, cfg)

def load_state():
    state = read_json(STATE_FILE, {})
    if not isinstance(state, dict):
        state = {}
    if not isinstance(state.get("last_gen"), dict):
        state["last_gen"] = {}
    return state

def save_state(state):
    write_json(STATE_FILE, state)

# ============== LÓGICA PURA ==============
def fmt_duration(seconds):
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, secs = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {secs}s" if secs else f"{minutes}m"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours}h {minutes}m" if minutes else f"{hours}h"
    days, hours = divmod(hours, 24)
    return f"{days}d {hours}h" if hours else f"{days}d"

def normalize(text):
    return " ".join(text.lower().split())

def get_custom_status_text(member):
    """Devuelve el texto del estado personalizado de un Member, o None si no hay."""
    for activity in member.activities:
        if isinstance(activity, discord.CustomActivity):
            return " ".join((activity.state or activity.name or "").split())
    return None

def resolve_tier(role_ids, cfg):
    """(cooldown en segundos, acceso a exclusivos). Gana el menor cooldown de todos los roles del usuario."""
    cooldown = int(cfg["default_cooldown"])
    exclusive = False
    for role_id in role_ids:
        tier = cfg["tiers"].get(str(role_id))
        if tier:
            cooldown = min(cooldown, int(tier.get("cooldown", cooldown)))
            exclusive = exclusive or bool(tier.get("exclusive", False))
    return cooldown, exclusive

def match_service(data, name):
    name = name.strip().lower()
    for key in data.keys():
        if key.lower() == name:
            return key
    return None

# ============== GUI ==============
FOOTER_TEXT = "free gen .gg/robiware!!"
COLOR_OK = 0x57F287
COLOR_WARN = 0xFEE75C
COLOR_ERR = 0xED4245
COLOR_MAIN = 0x5865F2
BAR_LEN = 10
BAR_CAP = 20      # con este stock o más la barra sale llena
LOW_STOCK = 10    # por debajo de esto el punto sale amarillo

LABELS = {"Netflix": "cookies"}
EMOJIS = {
    "Discord": "🎮",
    "Paramount": "📺",
    "Steam": "🎯",
    "Duolingo": "🦉",
    "HBOMax": "🎬",
    "Disney+": "✨",
    "AppleTV": "🍎",
    "Nitradas": "💎",
    "Netflix": "🍿",
    "Capcut": "✂️",
}

def stock_bar(n):
    if n <= 0:
        return "▱" * BAR_LEN
    filled = max(1, min(BAR_LEN, round(n / BAR_CAP * BAR_LEN)))
    return "▰" * filled + "▱" * (BAR_LEN - filled)

def stock_dot(n):
    if n <= 0:
        return "🔴"
    return "🟡" if n < LOW_STOCK else "🟢"

def build_stock_embed(data):
    cfg = load_config()
    exclusive = set(cfg["exclusive_services"])
    total = sum(len(v) for v in data.values())
    in_stock = sum(1 for v in data.values() if v)
    if total == 0:
        color = COLOR_ERR
    elif in_stock * 2 < len(data):
        color = COLOR_WARN
    else:
        color = COLOR_OK

    embed = discord.Embed(
        title="📦  Stock Disponible",
        description=(
            f"**{total}** cuentas en total  ·  **{in_stock}/{len(data)}** servicios con stock\n"
            f"Usa `/gen` para generar la tuya.\n"
            f"🟢 buen stock  🟡 poco  🔴 agotado  🔒 exclusivo"
        ),
        color=color,
        timestamp=discord.utils.utcnow(),
    )

    spacers = len(data) <= 16  # 2 columnas con hueco; con muchos servicios se respeta el límite de 25 fields
    for i, (service, accounts) in enumerate(list(data.items())[:25]):  # Discord admite 25 fields por embed
        n = len(accounts)
        tipo = LABELS.get(service, "accounts")
        lock = " 🔒" if service in exclusive else ""
        embed.add_field(
            name=f"{EMOJIS.get(service, '•')}  {service}{lock}",
            value=f"{stock_dot(n)} `{n}` {tipo}\n`{stock_bar(n)}`",
            inline=True,
        )
        if spacers and i % 2 == 1:
            embed.add_field(name="​", value="​", inline=True)

    if bot.user:
        embed.set_thumbnail(url=bot.user.display_avatar.url)
    embed.set_footer(text=f"{FOOTER_TEXT}  ·  actualizado")
    return embed

def error_embed(text, title="❌  No se pudo generar"):
    return discord.Embed(title=title, description=text, color=COLOR_ERR)

def build_panel_embed():
    embed = discord.Embed(
        title="🎁  Generador de cuentas",
        description=(
            "**Cómo usarlo**\n"
            f"`1`  Pon `{REQUIRED_STATUS}` en tu estado personalizado\n"
            "`2`  Elige un servicio en el menú de abajo\n"
            "`3`  Revisa tus mensajes privados 📬\n\n"
            "**Ver stock** muestra lo que hay y **Mi estado** tu cooldown y tu tier."
        ),
        color=COLOR_MAIN,
    )
    if bot.user:
        embed.set_thumbnail(url=bot.user.display_avatar.url)
    embed.set_footer(text=FOOTER_TEXT)
    return embed

class StockView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)
        self.message = None

    @discord.ui.button(label="Actualizar", emoji="🔄", style=discord.ButtonStyle.secondary)
    async def refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=build_stock_embed(load_stock()), view=self)

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

# ============== LOGS Y RESTOCK ==============
async def send_log(embed):
    cfg = load_config()
    channel_id = cfg.get("log_channel")
    if not channel_id:
        return
    channel = bot.get_channel(channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(channel_id)
        except discord.HTTPException:
            return
    try:
        await channel.send(embed=embed)
    except discord.HTTPException:
        pass

def log_embed(title, color, user=None, **fields):
    embed = discord.Embed(title=title, color=color, timestamp=discord.utils.utcnow())
    if user is not None:
        embed.add_field(name="Usuario", value=f"{user.mention}\n`{user.id}`", inline=True)
        embed.set_thumbnail(url=user.display_avatar.url)
    for name, value in fields.items():
        embed.add_field(name=name.replace("_", " ").capitalize(), value=str(value), inline=True)
    return embed

async def announce_restock(service, added, total):
    cfg = load_config()
    channel_id = cfg.get("restock_channel")
    if not channel_id or added <= 0:
        return
    channel = bot.get_channel(channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(channel_id)
        except discord.HTTPException:
            return
    emoji = EMOJIS.get(service, "•")
    tipo = LABELS.get(service, "accounts")
    embed = discord.Embed(
        title="🔔  Restock",
        description=f"**{emoji} {service}**  `+{added}` {tipo}\nAhora hay {stock_dot(total)} `{total}` disponibles. Usa `/gen`.",
        color=COLOR_OK,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text=FOOTER_TEXT)
    role_id = cfg.get("restock_ping_role")
    content = f"<@&{role_id}>" if role_id else None
    try:
        await channel.send(
            content=content,
            embed=embed,
            allowed_mentions=discord.AllowedMentions(roles=True, users=False, everyone=False),
        )
    except discord.HTTPException:
        pass

# ============== GENERAR ==============
async def respond(interaction, **kwargs):
    try:
        await interaction.response.send_message(**kwargs)
    except discord.HTTPException as e:
        print(f"Error respondiendo a la interacción: {e}", flush=True)

async def resolve_member(interaction):
    """interaction.user llega sin presencia: el Member con presencia está en la caché del servidor."""
    guild = interaction.guild
    member = guild.get_member(interaction.user.id)
    if member is None:
        try:
            member = await guild.fetch_member(interaction.user.id)
        except discord.HTTPException:
            member = interaction.user
    return member

async def do_generate(interaction: discord.Interaction, servicio: str):
    guild = interaction.guild
    if guild is None:
        await respond(
            interaction,
            embed=error_embed("Usa `/gen` dentro del servidor, no en mensajes privados."),
            ephemeral=True
        )
        return

    cfg = load_config()
    uid = str(interaction.user.id)

    entry = cfg["blacklist"].get(uid)
    if entry:
        embed = error_embed("Tu acceso al generador está bloqueado.", title="🚫  Blacklist")
        embed.add_field(name="Motivo", value=entry.get("reason") or "Sin motivo", inline=False)
        await respond(interaction, embed=embed, ephemeral=True)
        await send_log(log_embed("🚫  Intento bloqueado", COLOR_ERR, interaction.user, servicio=servicio))
        return

    member = await resolve_member(interaction)

    if member.status == discord.Status.offline:
        await respond(
            interaction,
            embed=error_embed(
                "No puedo ver tu estado porque apareces **desconectado / invisible**.\n"
                "Ponte en línea, ausente o No molestar y vuelve a intentar."
            ),
            ephemeral=True
        )
        return

    status_text = get_custom_status_text(member)
    if status_text is None or normalize(REQUIRED_STATUS) not in normalize(status_text):
        embed = error_embed("Pon este texto en tu **estado personalizado** y vuelve a intentar.")
        embed.add_field(name="🔎  El bot lee", value=f"```{status_text if status_text else '(sin estado personalizado)'}```", inline=False)
        embed.add_field(name="✏️  Tiene que contener", value=f"```{REQUIRED_STATUS}```", inline=False)
        embed.set_footer(text=FOOTER_TEXT)
        await respond(interaction, embed=embed, ephemeral=True)
        return

    data = load_stock()
    matched = match_service(data, servicio)
    if matched is None:
        disponibles = "\n".join(f"{EMOJIS.get(k, '•')} {k}" for k in data.keys())
        embed = error_embed("Ese servicio no existe.", title="❓  Servicio no encontrado")
        embed.add_field(name="Disponibles", value=disponibles or "(ninguno)", inline=False)
        await respond(interaction, embed=embed, ephemeral=True)
        return

    cooldown, vip = resolve_tier([r.id for r in getattr(member, "roles", [])], cfg)

    if matched in cfg["exclusive_services"] and not vip:
        vip_roles = [f"<@&{rid}>" for rid, t in cfg["tiers"].items() if t.get("exclusive")]
        embed = error_embed(
            f"**{matched}** es un servicio exclusivo.",
            title="🔒  Servicio exclusivo"
        )
        embed.add_field(name="Necesitas uno de estos roles", value=" ".join(vip_roles) or "(ninguno configurado)", inline=False)
        await respond(interaction, embed=embed, ephemeral=True)
        return

    emoji = EMOJIS.get(matched, "•")
    tipo = LABELS.get(matched, "accounts")
    now = int(time.time())
    outcome = None
    cuenta = None
    prev_last = None
    restante = 0
    wait = 0

    async with gen_lock:
        data = load_stock()
        accounts = data.get(matched)
        state = load_state()
        last = int(state["last_gen"].get(uid, 0))
        if accounts is None:
            outcome = "gone"
        elif cooldown > 0 and last + cooldown > now:
            outcome = "cooldown"
            wait = last + cooldown - now
        elif not accounts:
            outcome = "empty"
        else:
            cuenta = accounts.pop(0)
            save_stock(data)
            prev_last = state["last_gen"].get(uid)
            state["last_gen"][uid] = now
            save_state(state)
            restante = len(accounts)

    if outcome == "gone":
        await respond(interaction, embed=error_embed("Ese servicio acaba de ser eliminado.", title="❓  Servicio no encontrado"), ephemeral=True)
        return
    if outcome == "cooldown":
        embed = discord.Embed(
            title="⏳  Cooldown activo",
            description=f"Podrás generar otra cuenta <t:{now + wait}:R> (en **{fmt_duration(wait)}**).",
            color=COLOR_WARN,
        )
        embed.set_footer(text=FOOTER_TEXT)
        await respond(interaction, embed=embed, ephemeral=True)
        return
    if outcome == "empty":
        await respond(
            interaction,
            embed=discord.Embed(
                title=f"🔴  {emoji} {matched} sin stock",
                description="No queda nada de este servicio ahora mismo. Vuelve más tarde.",
                color=COLOR_WARN,
            ),
            ephemeral=True
        )
        return

    try:
        embed_dm = discord.Embed(
            title=f"✅  {emoji} {matched}",
            description=f"Aquí tienes tu {tipo[:-1] if tipo.endswith('s') else tipo}:\n```{cuenta}```",
            color=COLOR_OK,
            timestamp=discord.utils.utcnow(),
        )
        embed_dm.add_field(name="Servicio", value=f"{emoji} {matched}", inline=True)
        embed_dm.add_field(name="Stock restante", value=f"`{restante}`", inline=True)
        embed_dm.set_footer(text=FOOTER_TEXT)
        await interaction.user.send(embed=embed_dm)
    except discord.HTTPException:
        # No se entregó: devolver la cuenta al principio y quitar el cooldown que se acaba de aplicar
        async with gen_lock:
            data = load_stock()
            data.setdefault(matched, []).insert(0, cuenta)
            save_stock(data)
            state = load_state()
            if prev_last is None:
                state["last_gen"].pop(uid, None)
            else:
                state["last_gen"][uid] = prev_last
            save_state(state)
        await respond(
            interaction,
            embed=error_embed(
                "No pude enviarte DM.\n"
                "Abre tus mensajes privados (Ajustes del servidor → Mensajes directos) y vuelve a intentar.",
                title="📪  DM cerrado"
            ),
            ephemeral=True
        )
        return

    embed_public = discord.Embed(
        title="🎁  Cuenta generada",
        description=f"{interaction.user.mention} generó una cuenta de **{emoji} {matched}**.\nRevisa tus mensajes privados 📬",
        color=COLOR_MAIN,
        timestamp=discord.utils.utcnow(),
    )
    embed_public.add_field(name="Stock restante", value=f"{stock_dot(restante)} `{restante}` {tipo}", inline=True)
    if cooldown > 0:
        embed_public.add_field(name="Próxima gen", value=f"<t:{now + cooldown}:R>", inline=True)
    embed_public.set_thumbnail(url=interaction.user.display_avatar.url)
    embed_public.set_footer(text=FOOTER_TEXT)
    await respond(interaction, embed=embed_public)

    await send_log(log_embed(
        "🎁  Gen",
        COLOR_MAIN,
        interaction.user,
        servicio=f"{emoji} {matched}",
        stock_restante=restante,
        cooldown=fmt_duration(cooldown) if cooldown > 0 else "sin cooldown",
        tier="exclusivo" if vip else "normal",
    ))

async def service_autocomplete(interaction: discord.Interaction, current: str):
    data = load_stock()
    choices = [
        app_commands.Choice(name=f"{svc} ({len(accs)} stock)", value=svc)
        for svc, accs in data.items()
        if current.lower() in svc.lower()
    ]
    return choices[:25]

# ============== PANEL ==============
class PanelSelect(discord.ui.Select):
    def __init__(self):
        try:
            services = list(load_stock().keys())[:25]
        except (OSError, json.JSONDecodeError):
            services = []
        options = [
            discord.SelectOption(
                label=svc,
                value=svc,
                emoji=EMOJIS.get(svc),
                description=f"Generar {LABELS.get(svc, 'accounts')} de {svc}"[:100],
            )
            for svc in services
        ]
        if not options:
            options = [discord.SelectOption(label="Sin servicios", value="__none__")]
        super().__init__(
            custom_id="panel:gen",
            placeholder="🎁  Elige un servicio para generar…",
            min_values=1,
            max_values=1,
            options=options,
            row=0,
        )

    async def callback(self, interaction: discord.Interaction):
        await do_generate(interaction, self.values[0])
        # Re-editar el panel resetea la selección y refresca la lista de servicios
        try:
            await interaction.message.edit(view=PanelView())
        except (discord.HTTPException, AttributeError):
            pass

class PanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(PanelSelect())

    @discord.ui.button(label="Ver stock", emoji="📦", style=discord.ButtonStyle.secondary, custom_id="panel:stock", row=1)
    async def show_stock(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(embed=build_stock_embed(load_stock()), ephemeral=True)

    @discord.ui.button(label="Mi estado", emoji="👤", style=discord.ButtonStyle.secondary, custom_id="panel:me", row=1)
    async def my_status(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None:
            await interaction.response.send_message(embed=error_embed("Solo funciona dentro del servidor.", title="❌  Error"), ephemeral=True)
            return
        cfg = load_config()
        member = await resolve_member(interaction)
        cooldown, vip = resolve_tier([r.id for r in getattr(member, "roles", [])], cfg)
        last = int(load_state()["last_gen"].get(str(interaction.user.id), 0))
        remaining = last + cooldown - int(time.time())

        embed = discord.Embed(title="👤  Tu estado", color=COLOR_MAIN)
        embed.add_field(name="Cooldown", value=fmt_duration(cooldown) if cooldown > 0 else "sin cooldown", inline=True)
        embed.add_field(name="Exclusivos", value="🔒 sí" if vip else "no", inline=True)
        if str(interaction.user.id) in cfg["blacklist"]:
            embed.color = COLOR_ERR
            embed.add_field(name="Blacklist", value="🚫 bloqueado", inline=True)
        elif cooldown > 0 and remaining > 0:
            embed.add_field(name="Próxima gen", value=f"<t:{int(time.time()) + remaining}:R>", inline=False)
        else:
            embed.add_field(name="Próxima gen", value="✅ ya puedes generar", inline=False)
        embed.set_footer(text=FOOTER_TEXT)
        await interaction.response.send_message(embed=embed, ephemeral=True)

# ============== EVENTOS ==============
@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} | ID: {bot.user.id}", flush=True)
    try:
        if GUILD_ID:
            guild = discord.Object(id=GUILD_ID)
            tree.copy_global_to(guild=guild)
            await tree.sync(guild=guild)
        else:
            synced = await tree.sync()
            print(f"Slash commands sincronizados: {len(synced)}", flush=True)
    except Exception as e:
        print(f"Error sync: {e}", flush=True)

@tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.CheckFailure):
        message = "No tienes permisos para usar este comando."
    else:
        traceback.print_exception(type(error), error, error.__traceback__)
        message = "Error interno. Mira el log del bot."
    embed = error_embed(message, title="⚠️  Error")
    try:
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)
    except discord.HTTPException:
        pass

# ============== COMANDOS DE USUARIO ==============
@tree.command(name="stock", description="Muestra el stock actual de cuentas")
async def stock(interaction: discord.Interaction):
    view = StockView()
    await interaction.response.send_message(embed=build_stock_embed(load_stock()), view=view)
    view.message = await interaction.original_response()

@tree.command(name="gen", description="Genera una cuenta del servicio que elijas")
@app_commands.describe(servicio="El servicio que quieres generar")
@app_commands.autocomplete(servicio=service_autocomplete)
async def gen(interaction: discord.Interaction, servicio: str):
    await do_generate(interaction, servicio)

# ============== COMANDOS ADMIN: STOCK ==============
@tree.command(name="addstock", description="[ADMIN] Añade cuentas a un servicio")
@app_commands.describe(
    servicio="Nombre exacto del servicio",
    cuentas="Cuentas separadas por salto de línea o |"
)
@app_commands.autocomplete(servicio=service_autocomplete)
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def addstock(interaction: discord.Interaction, servicio: str, cuentas: str):
    nuevas = [c.strip() for c in cuentas.replace("|", "\n").splitlines() if c.strip()]
    async with gen_lock:
        data = load_stock()
        matched = match_service(data, servicio)
        if matched is None:
            matched = servicio.strip()
            data[matched] = []
        data[matched].extend(nuevas)
        save_stock(data)
        total = len(data[matched])

    await interaction.response.send_message(
        f"Añadidas **{len(nuevas)}** cuentas a **{matched}**. Stock actual: `{total}`",
        ephemeral=True
    )
    await announce_restock(matched, len(nuevas), total)
    await send_log(log_embed("📥  Stock añadido", COLOR_OK, interaction.user, servicio=matched, añadidas=len(nuevas), total=total))

@tree.command(name="removeservice", description="[ADMIN] Elimina un servicio completo")
@app_commands.autocomplete(servicio=service_autocomplete)
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def removeservice(interaction: discord.Interaction, servicio: str):
    async with gen_lock:
        data = load_stock()
        matched = match_service(data, servicio)
        if matched is None:
            await interaction.response.send_message("Ese servicio no existe.", ephemeral=True)
            return
        del data[matched]
        save_stock(data)
    await interaction.response.send_message(f"Servicio **{matched}** eliminado.", ephemeral=True)
    await send_log(log_embed("🗑️  Servicio eliminado", COLOR_ERR, interaction.user, servicio=matched))

@tree.command(name="clearstock", description="[ADMIN] Vacía el stock de un servicio")
@app_commands.autocomplete(servicio=service_autocomplete)
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def clearstock(interaction: discord.Interaction, servicio: str):
    async with gen_lock:
        data = load_stock()
        matched = match_service(data, servicio)
        if matched is None:
            await interaction.response.send_message("Ese servicio no existe.", ephemeral=True)
            return
        borradas = len(data[matched])
        data[matched] = []
        save_stock(data)
    await interaction.response.send_message(f"Stock de **{matched}** vaciado.", ephemeral=True)
    await send_log(log_embed("🧹  Stock vaciado", COLOR_WARN, interaction.user, servicio=matched, borradas=borradas))

# ============== COMANDOS ADMIN: PANEL ==============
@tree.command(name="panel", description="[ADMIN] Publica el panel del generador con menú desplegable")
@app_commands.describe(canal="Canal donde publicarlo (por defecto, este)")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def panel(interaction: discord.Interaction, canal: discord.TextChannel = None):
    target = canal or interaction.channel
    try:
        await target.send(embed=build_panel_embed(), view=PanelView())
    except discord.Forbidden:
        await interaction.response.send_message(
            embed=error_embed(f"No tengo permiso para escribir en {target.mention}.", title="❌  Sin permisos"),
            ephemeral=True
        )
        return
    await interaction.response.send_message(f"Panel publicado en {target.mention}.", ephemeral=True)

# ============== COMANDOS ADMIN: GRUPOS ==============
class AdminGroup(app_commands.Group):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.permissions.administrator


class ConfigGroup(AdminGroup, name="config", description="[ADMIN] Configuración del bot",
                  guild_only=True, default_permissions=discord.Permissions(administrator=True)):

    @app_commands.command(name="logs", description="Canal donde el bot registra cada gen y cada cambio")
    @app_commands.describe(canal="Canal de logs (privado para el staff)")
    async def logs(self, interaction: discord.Interaction, canal: discord.TextChannel):
        cfg = load_config()
        cfg["log_channel"] = canal.id
        save_config(cfg)
        await interaction.response.send_message(f"Logs en {canal.mention}.", ephemeral=True)
        await send_log(log_embed("⚙️  Canal de logs configurado", COLOR_MAIN, interaction.user))

    @app_commands.command(name="restock", description="Canal donde se anuncian las reposiciones")
    @app_commands.describe(canal="Canal de anuncios", ping="Rol a mencionar en cada restock (opcional)")
    async def restock(self, interaction: discord.Interaction, canal: discord.TextChannel, ping: discord.Role = None):
        cfg = load_config()
        cfg["restock_channel"] = canal.id
        cfg["restock_ping_role"] = ping.id if ping else None
        save_config(cfg)
        extra = f" con ping a {ping.mention}" if ping else ""
        await interaction.response.send_message(f"Restocks en {canal.mention}{extra}.", ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())
        await send_log(log_embed("⚙️  Canal de restock configurado", COLOR_MAIN, interaction.user))

    @app_commands.command(name="cooldown", description="Cooldown por defecto entre cada /gen")
    @app_commands.describe(minutos="Minutos (0 = sin cooldown)")
    async def cooldown(self, interaction: discord.Interaction, minutos: app_commands.Range[int, 0, 10080]):
        cfg = load_config()
        cfg["default_cooldown"] = minutos * 60
        save_config(cfg)
        await interaction.response.send_message(
            f"Cooldown por defecto: **{fmt_duration(minutos * 60) if minutos else 'sin cooldown'}**.", ephemeral=True)
        await send_log(log_embed("⚙️  Cooldown por defecto", COLOR_MAIN, interaction.user,
                                 nuevo=fmt_duration(minutos * 60) if minutos else "sin cooldown"))

    @app_commands.command(name="desactivar", description="Desactiva los logs o los anuncios de restock")
    @app_commands.describe(objetivo="Qué desactivar")
    @app_commands.choices(objetivo=[
        app_commands.Choice(name="Logs", value="logs"),
        app_commands.Choice(name="Restock", value="restock"),
    ])
    async def desactivar(self, interaction: discord.Interaction, objetivo: app_commands.Choice[str]):
        cfg = load_config()
        if objetivo.value == "logs":
            cfg["log_channel"] = None
        else:
            cfg["restock_channel"] = None
            cfg["restock_ping_role"] = None
        save_config(cfg)
        await interaction.response.send_message(f"**{objetivo.name}** desactivado.", ephemeral=True)

    @app_commands.command(name="ver", description="Muestra la configuración actual")
    async def ver(self, interaction: discord.Interaction):
        cfg = load_config()
        embed = discord.Embed(title="⚙️  Configuración", color=COLOR_MAIN)
        embed.add_field(name="Logs", value=f"<#{cfg['log_channel']}>" if cfg["log_channel"] else "desactivado", inline=True)
        embed.add_field(name="Restock", value=f"<#{cfg['restock_channel']}>" if cfg["restock_channel"] else "desactivado", inline=True)
        embed.add_field(name="Ping restock", value=f"<@&{cfg['restock_ping_role']}>" if cfg["restock_ping_role"] else "ninguno", inline=True)
        embed.add_field(name="Cooldown por defecto",
                        value=fmt_duration(cfg["default_cooldown"]) if cfg["default_cooldown"] > 0 else "sin cooldown", inline=True)
        embed.add_field(name="Tiers", value=f"`{len(cfg['tiers'])}`", inline=True)
        embed.add_field(name="Blacklist", value=f"`{len(cfg['blacklist'])}`", inline=True)
        embed.add_field(name="Servicios exclusivos", value=", ".join(cfg["exclusive_services"]) or "ninguno", inline=False)
        embed.set_footer(text=FOOTER_TEXT)
        await interaction.response.send_message(embed=embed, ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())


class BlacklistGroup(AdminGroup, name="blacklist", description="[ADMIN] Bloquea usuarios del generador",
                     guild_only=True, default_permissions=discord.Permissions(administrator=True)):

    @app_commands.command(name="add", description="Bloquea a un usuario")
    @app_commands.describe(usuario="Usuario a bloquear", razon="Motivo (se le muestra al usuario)")
    async def add(self, interaction: discord.Interaction, usuario: discord.User, razon: str = "Sin motivo"):
        cfg = load_config()
        cfg["blacklist"][str(usuario.id)] = {"reason": razon[:200], "by": interaction.user.id, "at": int(time.time())}
        save_config(cfg)
        await interaction.response.send_message(f"{usuario.mention} bloqueado.", ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())
        await send_log(log_embed("🚫  Blacklist añadido", COLOR_ERR, usuario, motivo=razon[:200], por=interaction.user.mention))

    @app_commands.command(name="remove", description="Desbloquea a un usuario")
    @app_commands.describe(usuario="Usuario a desbloquear")
    async def remove(self, interaction: discord.Interaction, usuario: discord.User):
        cfg = load_config()
        if cfg["blacklist"].pop(str(usuario.id), None) is None:
            await interaction.response.send_message("Ese usuario no está en la blacklist.", ephemeral=True)
            return
        save_config(cfg)
        await interaction.response.send_message(f"{usuario.mention} desbloqueado.", ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())
        await send_log(log_embed("✅  Blacklist quitado", COLOR_OK, usuario, por=interaction.user.mention))

    @app_commands.command(name="list", description="Lista los usuarios bloqueados")
    async def list(self, interaction: discord.Interaction):
        cfg = load_config()
        if not cfg["blacklist"]:
            await interaction.response.send_message("La blacklist está vacía.", ephemeral=True)
            return
        lines = [
            f"<@{uid}> `{uid}` · <t:{e.get('at', 0)}:d> · {e.get('reason') or 'Sin motivo'}"
            for uid, e in cfg["blacklist"].items()
        ]
        text = "\n".join(lines)
        if len(text) > 4000:
            text = text[:3990] + "\n…"
        embed = discord.Embed(title=f"🚫  Blacklist ({len(lines)})", description=text, color=COLOR_ERR)
        await interaction.response.send_message(embed=embed, ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())


class TierGroup(AdminGroup, name="tier", description="[ADMIN] Tiers por rol (cooldown y servicios exclusivos)",
                guild_only=True, default_permissions=discord.Permissions(administrator=True)):

    @app_commands.command(name="add", description="Crea o actualiza el tier de un rol")
    @app_commands.describe(
        rol="Rol que recibe el tier",
        cooldown_minutos="Cooldown de ese rol en minutos (0 = sin cooldown)",
        exclusivo="Puede generar los servicios marcados como exclusivos"
    )
    async def add(self, interaction: discord.Interaction, rol: discord.Role,
                  cooldown_minutos: app_commands.Range[int, 0, 10080], exclusivo: bool = False):
        cfg = load_config()
        cfg["tiers"][str(rol.id)] = {"cooldown": cooldown_minutos * 60, "exclusive": exclusivo}
        save_config(cfg)
        await interaction.response.send_message(
            f"Tier para {rol.mention}: cooldown **{fmt_duration(cooldown_minutos * 60) if cooldown_minutos else 'ninguno'}**, "
            f"exclusivos **{'sí' if exclusivo else 'no'}**.",
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        await send_log(log_embed("🏷️  Tier configurado", COLOR_MAIN, interaction.user, rol=rol.mention,
                                 cooldown=fmt_duration(cooldown_minutos * 60) if cooldown_minutos else "ninguno",
                                 exclusivos="sí" if exclusivo else "no"))

    @app_commands.command(name="remove", description="Quita el tier de un rol")
    @app_commands.describe(rol="Rol al que quitar el tier")
    async def remove(self, interaction: discord.Interaction, rol: discord.Role):
        cfg = load_config()
        if cfg["tiers"].pop(str(rol.id), None) is None:
            await interaction.response.send_message("Ese rol no tiene tier.", ephemeral=True)
            return
        save_config(cfg)
        await interaction.response.send_message(f"Tier de {rol.mention} eliminado.", ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())
        await send_log(log_embed("🏷️  Tier eliminado", COLOR_WARN, interaction.user, rol=rol.mention))

    @app_commands.command(name="list", description="Muestra los tiers y los servicios exclusivos")
    async def list(self, interaction: discord.Interaction):
        cfg = load_config()
        embed = discord.Embed(title="🏷️  Tiers", color=COLOR_MAIN)
        embed.add_field(
            name="Normal (sin rol de tier)",
            value=f"Cooldown {fmt_duration(cfg['default_cooldown']) if cfg['default_cooldown'] > 0 else 'ninguno'}",
            inline=False
        )
        for rid, t in cfg["tiers"].items():
            embed.add_field(
                name="​",
                value=f"<@&{rid}>\nCooldown **{fmt_duration(t['cooldown']) if t['cooldown'] > 0 else 'ninguno'}**"
                      f" · Exclusivos **{'sí' if t.get('exclusive') else 'no'}**",
                inline=False
            )
        embed.add_field(name="🔒 Servicios exclusivos", value=", ".join(cfg["exclusive_services"]) or "ninguno", inline=False)
        embed.set_footer(text="Si un usuario tiene varios roles con tier, gana el menor cooldown")
        await interaction.response.send_message(embed=embed, ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="exclusive", description="Marca o desmarca un servicio como exclusivo")
    @app_commands.describe(servicio="Servicio", activar="True = solo tiers exclusivos pueden generarlo")
    @app_commands.autocomplete(servicio=service_autocomplete)
    async def exclusive(self, interaction: discord.Interaction, servicio: str, activar: bool):
        data = load_stock()
        matched = match_service(data, servicio)
        if matched is None:
            await interaction.response.send_message("Ese servicio no existe.", ephemeral=True)
            return
        cfg = load_config()
        current = set(cfg["exclusive_services"])
        if activar:
            current.add(matched)
        else:
            current.discard(matched)
        cfg["exclusive_services"] = sorted(current)
        save_config(cfg)
        await interaction.response.send_message(
            f"**{matched}** ahora es {'🔒 exclusivo' if activar else 'público'}.", ephemeral=True)
        await send_log(log_embed("🔒  Exclusividad", COLOR_MAIN, interaction.user, servicio=matched,
                                 exclusivo="sí" if activar else "no"))


tree.add_command(ConfigGroup())
tree.add_command(BlacklistGroup())
tree.add_command(TierGroup())

# ============== KEEP-ALIVE ==============
async def keep_alive(request):
    return web.Response(text="Bot is alive")

async def start_web():
    app = web.Application()
    app.router.add_get("/", keep_alive)
    app.router.add_get("/ping", keep_alive)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    print(f"Keep-alive server corriendo en puerto {port}", flush=True)

async def main():
    print("Iniciando keep-alive...", flush=True)
    await start_web()
    print("Iniciando bot de Discord...", flush=True)
    async with bot:
        await bot.start(TOKEN)

if __name__ == "__main__":
    print("=== INICIANDO BOT ===", flush=True)
    print(f"Token presente: {'SÍ' if TOKEN and TOKEN != 'PON_TU_TOKEN_AQUI' else 'NO'} (longitud {len(TOKEN)}, formato bot: {TOKEN.count('.') == 2}, termina en ...{TOKEN[-4:]})", flush=True)

    if not TOKEN or TOKEN == "PON_TU_TOKEN_AQUI":
        print("ERROR: DISCORD_TOKEN no está configurado", flush=True)
    else:
        try:
            asyncio.run(main())
        except discord.LoginFailure:
            print("ERROR: Discord rechazó el token (401). Está reseteado, mal copiado o no es el token del bot.", flush=True)
            print("Developer Portal -> Bot -> Reset Token, y pégalo en Render -> Environment -> DISCORD_TOKEN (sin comillas ni espacios).", flush=True)
            raise
        except Exception as e:
            print(f"ERROR FATAL: {type(e).__name__}: {e}", flush=True)
            raise
