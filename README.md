# CODEVERSE — juego multijugador estilo chat

## Ejecutar en tu computadora (Windows)
1. Instala Python 3.10 o superior.
2. Abre esta carpeta en Visual Studio Code.
3. En la terminal ejecuta `py -m pip install -r requirements.txt`.
4. Ejecuta `py app.py`.
5. Abre http://127.0.0.1:5000.

## Publicar en internet con Render
Este proyecto incluye `render.yaml` para desplegar en Render con Gunicorn y WebSocket. La configuración usa un disco persistente para conservar la base SQLite entre reinicios. El disco persistente requiere un servicio Render de pago (plan Starter); revisa el precio vigente antes de confirmar.

1. Sube el contenido de esta carpeta a un repositorio GitHub.
2. Crea una cuenta en https://render.com y conecta GitHub.
3. En Render selecciona **New + → Blueprint** y elige el repositorio.
4. Render detectará `render.yaml`. Revisa el plan y el costo del disco/servicio antes de crear.
5. Cuando termine el despliegue, abre el dominio `https://arcadia-juego.onrender.com` que Render asigne (el nombre puede variar).

## Importante
- El juego permite entrar eligiendo un nombre, sin contraseña. Otra persona podría suplantar un nombre; no uses nombres sensibles ni datos personales.
- Es un prototipo público: antes de promocionarlo ampliamente conviene añadir protección contra spam, límites de comandos y autenticación/verificación de identidad.
- La base de datos guarda monedas e inventarios; el disco persistente evita que se borren al reiniciar el servicio.
- “Yape” es solo una moneda ficticia dentro del juego; no conecta con el servicio financiero real.
- No compartas secretos ni claves privadas en el repositorio.

## Últimos cambios de CODEVERSE
- Cooldowns persistentes por jugador: pesca y caza (4 min), minería y trabajo (5 min), contratación (2 h), cobros de trabajador y negocio (5 h), compra de negocio (6 h) y peleas (4 min).
- Los negocios se pueden comprar nuevamente al cumplir el cooldown; cada negocio suma 100 monedas al cobro.
- Peleas por desafío: `.pelear @jugador` envía el reto y el rival acepta con `.pelear "nombre de mascota"`. El combate se resuelve por rondas, entrega experiencia y monedas al ganador.
- Al escribir `@` aparecen sugerencias de los jugadores conectados.
- Los comandos aparecen con el nombre de quien los escribió y sus respuestas con el encabezado CODEVERSE.
