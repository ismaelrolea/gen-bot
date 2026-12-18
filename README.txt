BOT GEN - STOCK POR ARCHIVOS .TXT (soporta 100k+ cuentas)
=========================================================

CÓMO METER MUCHAS CUENTAS (2k, 10k, 100k...)
--------------------------------------------

Método recomendado (más fácil y estable):

1. Crea un archivo de texto, por ejemplo Steam.txt
2. Pon UNA cuenta por línea:
   user1:pass1
   user2:pass2
   email:pass
   cookie...
3. En Discord usa el comando:

   /addstock servicio:Steam archivo: (adjunta el .txt)

El bot lee el archivo completo y añade todas las líneas.


Método alternativo (GitHub):
- Dentro de la carpeta "stock/" del repo pon archivos:
  stock/Steam.txt
  stock/Netflix.txt
  etc.
- Cada línea = 1 cuenta
- Cuando hagas push, el bot los cargará al reiniciar.


Comandos importantes:
/addstock   → añade (texto o archivo .txt)
/clearstock → vacía un servicio
/removeservice → borra el servicio
/stock      → ver stock
/panel      → publica el panel bonito
/gen        → generar

Requisito para generar:
Poner en el ESTADO PERSONALIZADO: free gen .gg/robiware!!

Intents necesarios en el Developer Portal:
- Presence Intent
- Server Members Intent  
- Message Content Intent
