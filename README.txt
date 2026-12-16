BOT GEN DE CUENTAS - LISTO PARA RENDER + UPTIMEROBOT
====================================================

Archivos:
- bot.py
- stock.json
- requirements.txt

====================================================
PASOS PARA RENDER
====================================================

1. Crea cuenta en https://render.com

2. New + → Web Service

3. Conecta un repo de GitHub con estos archivos
   (o sube el zip a un repo nuevo)

4. Configura:
   - Runtime: Python 3
   - Build Command: pip install -r requirements.txt
   - Start Command: python bot.py

5. Environment Variables:
   DISCORD_TOKEN = tu_token_aqui

6. Create Web Service

Cuando termine de desplegar, copia la URL que te da Render
(ejemplo: https://gen-robiware.onrender.com)

====================================================
PASOS PARA UPTIMEROBOT (para que no se duerma)
====================================================

1. Entra a https://uptimerobot.com y crea cuenta

2. Add New Monitor

3. Monitor Type: HTTP(s)

4. Friendly Name: Gen Bot

5. URL: pega la URL de Render
   (https://tu-servicio.onrender.com)
   o https://tu-servicio.onrender.com/ping

6. Monitoring Interval: 5 minutes

7. Create Monitor

Listo. Ahora UptimeRobot le pega cada 5 min y el bot no se duerme.

====================================================
CÓMO METER CUENTAS
====================================================

Solo administradores:

/addstock
servicio: Steam
cuentas:
user1:pass1
user2:pass2

También puedes usar | :
user1:pass1 | user2:pass2

Nombres exactos:
Discord, Paramount, Steam, Duolingo, HBOMax, Disney+, AppleTV, Nitradas, Netflix, Capcut

Otros comandos admin:
/clearstock servicio:Steam
/removeservice servicio:Steam

====================================================
REQUISITO PARA USAR /gen
====================================================

El usuario debe tener como ESTADO PERSONALIZADO (custom status):
free gen .gg/robiware!!

IMPORTANTE: en https://discord.com/developers/applications → tu app → Bot,
activa "Presence Intent" y "Server Members Intent" y guarda. Sin eso
el bot no ve ningun estado y /gen siempre falla.
El usuario no puede estar en modo Invisible.
El bot no puede leer el About Me, Discord no lo expone a los bots.

====================================================
COMANDOS DE USUARIO
====================================================
/stock  -> stock con barras, boton Actualizar
/gen    -> genera cuenta (se envia al DM)
Panel   -> menu desplegable + botones "Ver stock" y "Mi estado"

====================================================
COMANDOS ADMIN (solo administradores)
====================================================
/panel [canal]                 publica el panel con menu desplegable
/addstock, /clearstock, /removeservice

/config logs canal             log de cada gen y cada cambio (no guarda la cuenta)
/config restock canal [ping]   anuncia reposiciones al usar /addstock
/config cooldown minutos       cooldown por defecto (0 = sin cooldown)
/config desactivar logs|restock
/config ver

/blacklist add usuario [razon] | remove usuario | list

/tier add rol cooldown_minutos [exclusivo]   cooldown propio para ese rol
/tier remove rol | /tier list
/tier exclusive servicio activar             solo tiers "exclusivo" lo generan
(con varios roles con tier gana el menor cooldown)

====================================================
ARCHIVOS QUE CREA EL BOT
====================================================
stock.json   cuentas
config.json  logs, restock, tiers, blacklist, exclusivos
state.json   ultimo /gen de cada usuario (cooldowns)
En Render gratis el disco se borra en cada redeploy: se pierden los tres.
