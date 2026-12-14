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
GUILD_ID = None          # pon el ID del server si quieres comandos solo ahí (más rápido), o None = global
STOCK_FILE = "stock.json"
REQUIRED_BIO = "free gen .gg/robiware!!"
# ====================================

intents = discord.Intents.default()
intents.message_content = True
intents.members = True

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

async def has_required_bio(user: discord.User | discord.Member) -> bool:
    bio = getattr(user, "bio", None)
    
    # Si no viene el bio, lo pedimos a la API
    if bio is None:
        try:
            fetched = await bot.fetch_user(user.id)
            bio = getattr(fetched, "bio", None) or ""
        except Exception:
            bio = ""
    
    bio = bio or ""
    return REQUIRED_BIO.lower() in bio.lower()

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

@tree.command(name="stock", description="Muestra el stock actual de cuentas")
async def stock(interaction: discord.Interaction):
    data = load_stock()

    labels = {
        "Discord": "accounts",
        "Paramount": "accounts",
        "Steam": "accounts",
        "Duolingo": "accounts",
        "HBOMax": "accounts",
        "Disney+": "accounts",
        "AppleTV": "accounts",
        "Nitradas": "accounts",
        "Netflix": "cookies",
        "Capcut": "accounts"
    }

    lines = []
    for service, accounts in data.items():
        tipo = labels.get(service, "accounts")
        cantidad = len(accounts)
        lines.append(f"**{service}**\nStock: `{cantidad}` {tipo} available")

    embed = discord.Embed(
        title="📦 Stock Actual",
        description="\n\n".join(lines),
        color=0x2b2d31
    )
    embed.set_footer(text="free gen .gg/robiware!!")
    await interaction.response.send_message(embed=embed)

@tree.command(name="gen", description="Genera una cuenta del servicio que elijas")
@app_commands.describe(servicio="El servicio que quieres generar")
async def gen(interaction: discord.Interaction, servicio: str):
    if not await has_required_bio(interaction.user):
        await interaction.response.send_message(
            f"❌ Pon esto en tu **About Me** para poder generar:\n```{REQUIRED_BIO}```",
            ephemeral=True
        )
        return

    data = load_stock()
    servicio = servicio.strip()

    matched = None
    for key in data.keys():
        if key.lower() == servicio.lower():
            matched = key
            break

    if matched is None:
        disponibles = ", ".join(data.keys())
        await interaction.response.send_message(
            f"Servicio no encontrado.\nDisponibles: `{disponibles}`",
            ephemeral=True
        )
        return

    accounts = data[matched]
    if not accounts:
        await interaction.response.send_message(
            f"**{matched}** tiene 0 stock, vuelve otro día.",
            ephemeral=True
        )
        return

    cuenta = accounts.pop(0)
    save_stock(data)

    try:
        embed_dm = discord.Embed(
            title=f"✅ Cuenta {matched}",
            description=f"```{cuenta}```",
            color=0x57F287
        )
        embed_dm.set_footer(text="free gen .gg/robiware!!")
        await interaction.user.send(embed=embed_dm)
    except discord.Forbidden:
        data[matched].insert(0, cuenta)
        save_stock(data)
        await interaction.response.send_message(
            "No pude enviarte DM. Abre tus mensajes privados y vuelve a intentar.",
            ephemeral=True
        )
        return

    embed_public = discord.Embed(
        description=f"{interaction.user.mention} generó una cuenta de **{matched}**. Se envió a su DM.",
        color=0x5865F2
    )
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

# ============== KEEP-ALIVE PARA RENDER + UPTIMEROBOT ==============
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
