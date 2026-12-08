# Console design decision

The image grid is the main work surface. A narrow left column holds upload and job
selection; the wide right column holds the image and selected tile's attempt records.
Full-width process lanes and the ready queue sit beneath it. Administration is in an
expandable lower section, so it does not obscure the mandatory views.

Palette: canvas #eef3fa, surface #ffffff, ink #172d4c, running #245bcc,
committed #137d67, retry/failure #b85c17. Segoe UI/system sans for Chinese and English;
tabular numerals for PIDs and times. Borders group related mechanisms; color always
comes with a state label. No decorative animations or invented status metrics.

Review against brief: a generic metrics-card dashboard would hide the image and
scheduling evidence. This layout instead gives the image grid and real PID lanes the
most room. The tile inspector has both a keyboard-accessible selector and canvas hit
testing. Real pixels are fetched only after server-side durable commit. Empty/offline
states give a next action and never display simulated progress.
