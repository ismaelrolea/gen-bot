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
STOCK_DIR = Path("stock")          # carpeta con los .txt (Steam.txt, Netflix.txt, ...)
CONFIG_FILE = "config.json"
STATE_FILE = "state.json"
REQUIRED_STATUS = "free gen .gg/robiware!!"
DEFAULT_COOLDOWN = 1800
# ====================================

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.presences = True

gen_lock = None

class GenBot(commands.Bot):
    async def setup_hook(self):
        global gen_lock
        gen_lock = asyncio.Lock()
        self.add_view(PanelView())

bot = GenBot(command_prefix="!", intents=intents)
tree = bot.tree

# ============== PERSISTENCIA ==============
DEFAULT_CONFIG = {
    "log_channel": None,
    "restock_channel": None,
    "restock_ping_role": None,
    "default_cooldown": DEFAULT_COOLDOWN,
    "tiers": {},
    "exclusive_services": [],
    "blacklist": {},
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

def ensure_stock_dir():
    STOCK_DIR.mkdir(exist_ok=True)

def load_stock():
    """Carga todos los .txt de la carpeta stock/ → dict {servicio: [cuentas]}"""
    ensure_stock_dir()
    data = {}
    for path in sorted(STOCK_DIR.glob("*.txt")):
        service = path.stem  # nombre del archivo sin .txt
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                accounts = [line.strip() for line in f if line.strip()]
            data[service] = accounts
        except Exception as e:
            print(f"Error leyendo {path}: {e}", flush=True)
            data[service] = []
    # Si no hay ningún txt, crear los básicos vacíos
    if not data:
        for name in ["Discord", "Paramount", "Steam", "Duolingo", "HBOMax", "Disney+", "AppleTV", "Nitradas", "Netflix", "Capcut"]:
            (STOCK_DIR / f"{name}.txt").touch()
            data[name] = []
    return data

def save_service(service: str, accounts: list):
    """Guarda la lista de un servicio en su .txt"""
    ensure_stock_dir()
    path = STOCK_DIR / f"{service}.txt"
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(accounts) + ("\n" if accounts else ""))

def append_accounts(service: str, nuevas: list):
    """Añade cuentas al final del .txt sin cargar todo en memoria si es posible"""
    ensure_stock_dir()
    path = STOCK_DIR / f"{service}.txt"
    with open(path, "a", encoding="utf-8") as f:
        for acc in nuevas:
            f.write(acc + "\n")

def count_accounts(service: str) -> int:
    path = STOCK_DIR / f"{service}.txt"
    if not path.exists():
        return 0
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return sum(1 for line in f if line.strip())

def pop_account(service: str):
    """Saca la primera cuenta del .txt de forma relativamente eficiente"""
    path = STOCK_DIR / f"{service}.txt"
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()
        # quitar vacías del principio
        while lines and not lines[0].strip():
            lines.pop(0)
        if not lines:
            return None
        cuenta = lines[0].strip()
        rest = "".join(lines[1:])
        with open(path, "w", encoding="utf-8") as f:
            f.write(rest)
        return cuenta
    except Exception as e:
        print(f"Error pop {service}: {e}", flush=True)
        return None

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
    for activity in member.activities:
        if isinstance(activity, discord.CustomActivity):
            return " ".join((activity.state or activity.name or "").split())
    return None

def resolve_tier(role_ids, cfg):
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
BAR_CAP = 20
LOW_STOCK = 10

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
            f"Usa `/gen` o el panel para generar.\n"
            f"🟢 buen stock  🟡 poco  🔴 agotado  🔒 exclusivo"
        ),
        color=color,
        timestamp=discord.utils.utcnow(),
    )

    spacers = len(data) <= 16
    for i, (service, accounts) in enumerate(list(data.items())[:25]):
        n = len(accounts)
        tipo = LABELS.get(service, "accounts")
        lock = " 🔒" if service in exclusive else ""
        embed.add_field(
            name=f"{EMOJIS.get(service, '•')}  {service}{lock}",
            value=f"{stock_dot(n)} `{n}` {tipo}\n`{stock_bar(n)}`",
            inline=True,
        )
        if spacers and i % 2 == 1:
            embed.add_field(name="\u200b", value="\u200b", inline=True)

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
            f"`1`  Pon `{REQUIRED_STATUS}` en tu **estado personalizado**\n"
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

async def respond(interaction, **kwargs):
    if interaction.response.is_done():
        await interaction.followup.send(**kwargs)
    else:
        await interaction.response.send_message(**kwargs)

async def send_log(embed):
    cfg = load_config()
    channel_id = cfg.get("log_channel")
    if not channel_id:
        return
    channel = bot.get_channel(int(channel_id))
    if channel:
        try:
            await channel.send(embed=embed)
        except Exception:
            pass

def log_embed(title, color, user, **fields):
    embed = discord.Embed(title=title, color=color, timestamp=discord.utils.utcnow())
    embed.set_author(name=str(user), icon_url=user.display_avatar.url)
    for k, v in fields.items():
        embed.add_field(name=k.replace("_", " ").title(), value=str(v), inline=True)
    return embed

async def announce_restock(service, added, total):
    cfg = load_config()
    channel_id = cfg.get("restock_channel")
    if not channel_id:
        return
    channel = bot.get_channel(int(channel_id))
    if not channel:
        return
    emoji = EMOJIS.get(service, "•")
    tipo = LABELS.get(service, "accounts")
    embed = discord.Embed(
        title="🔔  Restock",
        description=f"**{emoji} {service}**  `+{added}` {tipo}\nAhora hay {stock_dot(total)} `{total}` disponibles.",
        color=COLOR_OK,
        timestamp=discord.utils.utcnow(),
    )
    content = None
    role_id = cfg.get("restock_ping_role")
    if role_id:
        content = f"<@&{role_id}>"
    try:
        await channel.send(content=content, embed=embed)
    except Exception:
        pass

# ============== COMANDOS ==============
@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} | ID: {bot.user.id}", flush=True)
    ensure_stock_dir()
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

@tree.command(name="stock", description="Muestra el stock actual de cuentas")
async def stock(interaction: discord.Interaction):
    view = StockView()
    await interaction.response.send_message(embed=build_stock_embed(load_stock()), view=view)
    view.message = await interaction.original_response()

@tree.command(name="gen", description="Genera una cuenta del servicio que elijas")
@app_commands.describe(servicio="El servicio que quieres generar")
async def gen(interaction: discord.Interaction, servicio: str):
    cfg = load_config()
    uid = str(interaction.user.id)

    # Blacklist
    if uid in cfg.get("blacklist", {}):
        reason = cfg["blacklist"][uid].get("reason", "Sin motivo")
        await respond(interaction, embed=error_embed(f"Estás en la blacklist.\nMotivo: {reason}"), ephemeral=True)
        return

    guild = interaction.guild
    if guild is None:
        await respond(interaction, embed=error_embed("Usa `/gen` dentro del servidor."), ephemeral=True)
        return

    member = guild.get_member(interaction.user.id)
    if member is None:
        try:
            member = await guild.fetch_member(interaction.user.id)
        except discord.HTTPException:
            member = interaction.user

    if getattr(member, "status", None) == discord.Status.offline:
        await respond(interaction, embed=error_embed(
            "No puedo ver tu estado porque apareces **desconectado / invisible**.\n"
            "Ponte en línea, ausente o No molestar y vuelve a intentar."
        ), ephemeral=True)
        return

    status_text = get_custom_status_text(member)
    if status_text is None or normalize(REQUIRED_STATUS) not in normalize(status_text):
        embed = error_embed("Pon este texto en tu **estado personalizado** y vuelve a usar `/gen`.")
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
        embed = error_embed(f"**{matched}** es un servicio exclusivo.", title="🔒  Servicio exclusivo")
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
        accounts = data.get(matched, [])
        state = load_state()
        last = int(state["last_gen"].get(uid, 0))
        if matched not in data:
            outcome = "gone"
        elif cooldown > 0 and last + cooldown > now:
            outcome = "cooldown"
            wait = last + cooldown - now
        elif not accounts:
            outcome = "empty"
        else:
            cuenta = accounts.pop(0)
            save_service(matched, accounts)
            prev_last = state["last_gen"].get(uid)
            state["last_gen"][uid] = now
            save_state(state)
            restante = len(accounts)

    if outcome == "gone":
        await respond(interaction, embed=error_embed("Ese servicio acaba de ser eliminado."), ephemeral=True)
        return
    if outcome == "cooldown":
        embed = discord.Embed(
            title="⏳  Cooldown activo",
            description=f"Podrás generar otra cuenta <t:{now + wait}:R> (en **{fmt_duration(wait)}**).",
            color=COLOR_WARN,
        )
        await respond(interaction, embed=embed, ephemeral=True)
        return
    if outcome == "empty":
        await respond(interaction, embed=discord.Embed(
            title=f"🔴  {emoji} {matched} sin stock",
            description="No queda nada de este servicio ahora mismo.",
            color=COLOR_WARN,
        ), ephemeral=True)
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
        async with gen_lock:
            data = load_stock()
            data.setdefault(matched, []).insert(0, cuenta)
            save_service(matched, data[matched])
            state = load_state()
            if prev_last is None:
                state["last_gen"].pop(uid, None)
            else:
                state["last_gen"][uid] = prev_last
            save_state(state)
        await respond(interaction, embed=error_embed(
            "No pude enviarte DM.\nAbre tus mensajes privados y vuelve a intentar.",
            title="📪  DM cerrado"
        ), ephemeral=True)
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
        "🎁  Gen", COLOR_MAIN, interaction.user,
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

@gen.autocomplete("servicio")
async def gen_autocomplete(interaction: discord.Interaction, current: str):
    return await service_autocomplete(interaction, current)

# ============== PANEL ==============
class ServiceSelect(discord.ui.Select):
    def __init__(self):
        options = []
        data = load_stock()
        for svc in list(data.keys())[:25]:
            n = len(data[svc])
            options.append(discord.SelectOption(
                label=svc,
                description=f"{n} stock",
                emoji=EMOJIS.get(svc, "•"),
                value=svc
            ))
        if not options:
            options = [discord.SelectOption(label="Sin servicios", value="none")]
        super().__init__(placeholder="Elige un servicio para generar...", options=options, custom_id="panel:select")

    async def callback(self, interaction: discord.Interaction):
        if self.values[0] == "none":
            await interaction.response.send_message("No hay servicios configurados.", ephemeral=True)
            return
        # Reutilizar la lógica de /gen
        await gen.callback(interaction, self.values[0])

class PanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(ServiceSelect())

    @discord.ui.button(label="Ver stock", emoji="📦", style=discord.ButtonStyle.secondary, custom_id="panel:stock", row=1)
    async def show_stock(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(embed=build_stock_embed(load_stock()), ephemeral=True)

    @discord.ui.button(label="Mi estado", emoji="👤", style=discord.ButtonStyle.secondary, custom_id="panel:status", row=1)
    async def my_status(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = load_config()
        uid = str(interaction.user.id)
        state = load_state()
        last = int(state["last_gen"].get(uid, 0))
        member = interaction.guild.get_member(interaction.user.id) if interaction.guild else None
        roles = [r.id for r in getattr(member, "roles", [])] if member else []
        cooldown, vip = resolve_tier(roles, cfg)
        now = int(time.time())
        remaining = max(0, last + cooldown - now) if cooldown > 0 else 0

        embed = discord.Embed(title="👤  Tu estado", color=COLOR_MAIN)
        embed.add_field(name="Cooldown", value=f"`{fmt_duration(cooldown)}`" if cooldown > 0 else "Sin cooldown", inline=True)
        embed.add_field(name="Tier", value="Exclusivo 🔒" if vip else "Normal", inline=True)
        if remaining > 0:
            embed.add_field(name="Puedes generar", value=f"<t:{now + remaining}:R>", inline=False)
        else:
            embed.add_field(name="Puedes generar", value="**Ahora mismo** ✅", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

# ============== ADMIN: STOCK ==============
@tree.command(name="addstock", description="[ADMIN] Añade cuentas a un servicio (texto o archivo .txt)")
@app_commands.describe(
    servicio="Nombre exacto del servicio",
    cuentas="Cuentas separadas por salto de línea o | (opcional si subes archivo)",
    archivo="Archivo .txt con una cuenta por línea (para miles de cuentas)"
)
@app_commands.autocomplete(servicio=service_autocomplete)
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def addstock(
    interaction: discord.Interaction,
    servicio: str,
    cuentas: str = None,
    archivo: discord.Attachment = None
):
    await interaction.response.defer(ephemeral=True)

    nuevas = []

    # 1. Desde el parámetro de texto
    if cuentas:
        nuevas.extend([c.strip() for c in cuentas.replace("|", "\n").splitlines() if c.strip()])

    # 2. Desde archivo .txt adjunto
    if archivo:
        if not archivo.filename.lower().endswith(".txt"):
            await interaction.followup.send("❌ El archivo tiene que ser un `.txt`", ephemeral=True)
            return
        try:
            content = await archivo.read()
            text = content.decode("utf-8", errors="ignore")
            from_file = [line.strip() for line in text.splitlines() if line.strip()]
            nuevas.extend(from_file)
        except Exception as e:
            await interaction.followup.send(f"❌ Error leyendo el archivo: {e}", ephemeral=True)
            return

    if not nuevas:
        await interaction.followup.send(
            "No se recibió ninguna cuenta.\n"
            "Puedes:\n"
            "• Pegar las cuentas en el parámetro `cuentas`\n"
            "• O adjuntar un archivo `.txt` con una cuenta por línea",
            ephemeral=True
        )
        return

    async with gen_lock:
        data = load_stock()
        matched = match_service(data, servicio)
        if matched is None:
            matched = servicio.strip()
        append_accounts(matched, nuevas)
        total = count_accounts(matched)

    await interaction.followup.send(
        f"✅ Añadidas **{len(nuevas)}** cuentas a **{matched}**.\nStock actual: `{total}`",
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
        path = STOCK_DIR / f"{matched}.txt"
        if path.exists():
            path.unlink()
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
        borradas = len(data.get(matched, []))
        save_service(matched, [])
    await interaction.response.send_message(f"Stock de **{matched}** vaciado ({borradas} borradas).", ephemeral=True)
    await send_log(log_embed("🧹  Stock vaciado", COLOR_WARN, interaction.user, servicio=matched, borradas=borradas))

@tree.command(name="panel", description="[ADMIN] Publica el panel del generador")
@app_commands.describe(canal="Canal donde publicarlo")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def panel(interaction: discord.Interaction, canal: discord.TextChannel = None):
    target = canal or interaction.channel
    try:
        await target.send(embed=build_panel_embed(), view=PanelView())
    except discord.Forbidden:
        await interaction.response.send_message(embed=error_embed(f"No tengo permiso en {target.mention}."), ephemeral=True)
        return
    await interaction.response.send_message(f"Panel publicado en {target.mention}.", ephemeral=True)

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
    print(f"Token presente: {'SÍ' if TOKEN and TOKEN != 'PON_TU_TOKEN_AQUI' else 'NO'}", flush=True)
    if not TOKEN or TOKEN == "PON_TU_TOKEN_AQUI":
        print("ERROR: DISCORD_TOKEN no está configurado", flush=True)
    else:
        try:
            asyncio.run(main())
        except Exception as e:
            print(f"ERROR FATAL: {type(e).__name__}: {e}", flush=True)
            raise
