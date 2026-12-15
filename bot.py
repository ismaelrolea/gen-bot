import discord
from discord import app_commands
from discord.ext import commands
import json
import os
from pathlib import Path
from aiohttp import web
import asyncio

# ============== CONFIG ==============
TOKEN = os.getenv("DISCORD_TOKEN") or "PON_TU_TOKEN_AQUI"
GUILD_ID = None
STOCK_FILE = "stock.json"
REQUIRED_STATUS = "free gen .gg/robiware!!"
# ====================================

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.presences = True  # privilegiado: activar "Presence Intent" en el Developer Portal

bot = commands.Bot(command_prefix="!", intents=intents)
tree = bot.tree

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
    with open(STOCK_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)

def get_custom_status_text(member):
    """Devuelve el texto del estado personalizado de un Member, o None si no hay."""
    for activity in member.activities:
        if isinstance(activity, discord.CustomActivity):
            return " ".join((activity.state or activity.name or "").split())
    return None

def normalize(text):
    return " ".join(text.lower().split())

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
            f"🟢 buen stock  🟡 poco  🔴 agotado"
        ),
        color=color,
        timestamp=discord.utils.utcnow(),
    )

    spacers = len(data) <= 16  # 2 columnas con hueco; con muchos servicios se respeta el límite de 25 fields
    for i, (service, accounts) in enumerate(list(data.items())[:25]):  # Discord admite 25 fields por embed
        n = len(accounts)
        tipo = LABELS.get(service, "accounts")
        embed.add_field(
            name=f"{EMOJIS.get(service, '•')}  {service}",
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

@tree.command(name="stock", description="Muestra el stock actual de cuentas")
async def stock(interaction: discord.Interaction):
    view = StockView()
    await interaction.response.send_message(embed=build_stock_embed(load_stock()), view=view)
    view.message = await interaction.original_response()

@tree.command(name="gen", description="Genera una cuenta del servicio que elijas")
@app_commands.describe(servicio="El servicio que quieres generar")
async def gen(interaction: discord.Interaction, servicio: str):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            embed=error_embed("Usa `/gen` dentro del servidor, no en mensajes privados."),
            ephemeral=True
        )
        return

    # interaction.user llega sin presencia; hay que sacar el Member de la caché del servidor
    member = guild.get_member(interaction.user.id)
    if member is None:
        try:
            member = await guild.fetch_member(interaction.user.id)
        except discord.HTTPException:
            member = interaction.user

    if member.status == discord.Status.offline:
        await interaction.response.send_message(
            embed=error_embed(
                "No puedo ver tu estado porque apareces **desconectado / invisible**.\n"
                "Ponte en línea, ausente o No molestar y vuelve a intentar."
            ),
            ephemeral=True
        )
        return

    status_text = get_custom_status_text(member)
    if status_text is None or normalize(REQUIRED_STATUS) not in normalize(status_text):
        embed = error_embed("Pon este texto en tu **estado personalizado** y vuelve a usar `/gen`.")
        embed.add_field(name="🔎  El bot lee", value=f"```{status_text if status_text else '(sin estado personalizado)'}```", inline=False)
        embed.add_field(name="✏️  Tiene que contener", value=f"```{REQUIRED_STATUS}```", inline=False)
        embed.set_footer(text=FOOTER_TEXT)
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return

    data = load_stock()
    servicio = servicio.strip()

    matched = None
    for key in data.keys():
        if key.lower() == servicio.lower():
            matched = key
            break

    if matched is None:
        disponibles = "\n".join(f"{EMOJIS.get(k, '•')} {k}" for k in data.keys())
        embed = error_embed("Ese servicio no existe.", title="❓  Servicio no encontrado")
        embed.add_field(name="Disponibles", value=disponibles or "(ninguno)", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return

    emoji = EMOJIS.get(matched, "•")
    accounts = data[matched]
    if not accounts:
        await interaction.response.send_message(
            embed=discord.Embed(
                title=f"🔴  {emoji} {matched} sin stock",
                description="No queda nada de este servicio ahora mismo. Vuelve más tarde.",
                color=COLOR_WARN,
            ),
            ephemeral=True
        )
        return

    cuenta = accounts.pop(0)
    save_stock(data)
    restante = len(data[matched])
    tipo = LABELS.get(matched, "accounts")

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
    except discord.Forbidden:
        data[matched].insert(0, cuenta)
        save_stock(data)
        await interaction.response.send_message(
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
    embed_public.set_thumbnail(url=interaction.user.display_avatar.url)
    embed_public.set_footer(text=FOOTER_TEXT)
    await interaction.response.send_message(embed=embed_public)

@gen.autocomplete("servicio")
async def gen_autocomplete(interaction: discord.Interaction, current: str):
    data = load_stock()
    choices = [
        app_commands.Choice(name=f"{svc} ({len(accs)} stock)", value=svc)
        for svc, accs in data.items()
        if current.lower() in svc.lower()
    ]
    return choices[:25]

@tree.command(name="addstock", description="[ADMIN] Añade cuentas a un servicio")
@app_commands.describe(
    servicio="Nombre exacto del servicio",
    cuentas="Cuentas separadas por salto de línea o |"
)
@app_commands.default_permissions(administrator=True)
async def addstock(interaction: discord.Interaction, servicio: str, cuentas: str):
    data = load_stock()
    servicio = servicio.strip()

    matched = None
    for key in data.keys():
        if key.lower() == servicio.lower():
            matched = key
            break
    if matched is None:
        matched = servicio
        data[matched] = []

    nuevas = [c.strip() for c in cuentas.replace("|", "\n").splitlines() if c.strip()]
    data[matched].extend(nuevas)
    save_stock(data)

    await interaction.response.send_message(
        f"Añadidas **{len(nuevas)}** cuentas a **{matched}**. Stock actual: `{len(data[matched])}`",
        ephemeral=True
    )

@tree.command(name="removeservice", description="[ADMIN] Elimina un servicio completo")
@app_commands.default_permissions(administrator=True)
async def removeservice(interaction: discord.Interaction, servicio: str):
    data = load_stock()
    matched = None
    for key in data.keys():
        if key.lower() == servicio.lower():
            matched = key
            break
    if matched is None:
        await interaction.response.send_message("Ese servicio no existe.", ephemeral=True)
        return
    del data[matched]
    save_stock(data)
    await interaction.response.send_message(f"Servicio **{matched}** eliminado.", ephemeral=True)

@tree.command(name="clearstock", description="[ADMIN] Vacía el stock de un servicio")
@app_commands.default_permissions(administrator=True)
async def clearstock(interaction: discord.Interaction, servicio: str):
    data = load_stock()
    matched = None
    for key in data.keys():
        if key.lower() == servicio.lower():
            matched = key
            break
    if matched is None:
        await interaction.response.send_message("Ese servicio no existe.", ephemeral=True)
        return
    data[matched] = []
    save_stock(data)
    await interaction.response.send_message(f"Stock de **{matched}** vaciado.", ephemeral=True)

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
