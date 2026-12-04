# Basket Scoreboard + Regia diretta

Il computer fa da server e da **Regia**, il telefono fa **solo da camera**. Tutti sulla stessa rete del routerino.

**Come funziona (pensato per non scaldare il telefono)**
- **Telefono (Studio)**: prende la ripresa dalla camera e la invia così com'è, con una sola codifica hardware. Non disegna né ricodifica niente. A schermo vede la ripresa con tabellino e watermark sovrapposti come livello grafico (costo quasi nullo).
- **Computer**: riceve il video, lo ritaglia in 16:9, ci sovrappone il tabellino (disegnato con Pillow e riletto 10 volte al secondo da ffmpeg), ricodifica una volta sola e invia a tutte le destinazioni. Dallo stesso ffmpeg esce anche un video di anteprima leggero (640x360, 30 fps, sempre uguale qualunque sia la qualità scelta).
- **Regia (PC)**: anteprima fluida del programma, **anche prima di andare in diretta**, con ~3 secondi di ritardo voluto per evitare scatti. Fuori diretta il telefono invia solo un video leggero (senza audio) e solo se la Regia è aperta; si disattiva dalla spunta sotto l'anteprima, vai/termina diretta, gira camera (non durante la diretta), destinazioni, sovraimpressione e **tabellone** (punti +1/+2/+3, falli, timeout, possesso, cronometro, periodo, nomi; spazio = start/stop).
- **Controller** (opzionale): la stessa gestione punti da un secondo dispositivo; **Tabellone**: schermo per il pubblico.

**Consigli per il telefono**: 720p è il giusto compromesso (1080p scalda di più), caricabatterie collegato, telefono all'ombra e non dentro una cover spessa, wifi a 5 GHz vicino al router. L'audio e la camera si chiedono una sola volta.

## Prima volta (sul computer)

    brew install ffmpeg
    pip install -r requirements.txt
    python server/server.py

Si apre la **Regia**. Da lì:

1. Inquadra il QR **Studio** col telefono della camera. Al primo accesso tocca Avanzate, poi Procedi (certificato autofirmato: serve il https perché il telefono dia accesso alla camera). Tocca Avvia camera e consenti camera e microfono: subito dopo il telefono mostra la ripresa con le grafiche.
2. I punti si gestiscono dalla Regia stessa; se vuoi, inquadra il QR **Controller** con un altro dispositivo.
3. In "Dove trasmettere" attiva Twitch, YouTube e/o Facebook e incolla la chiave di stream. Le chiavi restano sul computer (`data/config.json`).
4. In "Sovraimpressione" scegli posizione del tabellino e del watermark (logo o testo).
5. **Vai in diretta** dalla Regia.

## Consigli

- Fai prima una prova attivando solo "Registra sul computer": salva un file in `data/rec/` senza andare online.
- Telefono in orizzontale, in carica, con blocco schermo disattivato: se lo schermo si spegne il video si ferma.
- Ogni piattaforma attiva carica un flusso separato dal routerino: con 3 piattaforme a 720p servono circa 10,5 Mbps di upload.
- Il tabellino segnala BONUS dal 4° fallo di squadra nel periodo (costante `BONUS_AT` in `web/shared/draw.js`).
- Gli indirizzi RTMP delle piattaforme sono in cima a `server/server.py` (`BASES`).
- La rete del routerino deve essere privata: chiunque ci sia collegato può aprire Regia e Controller.

Opzionali: `data/Buzzer.wav`, `web/shared/scoreboard.ttf`.
