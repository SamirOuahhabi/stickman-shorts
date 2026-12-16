# Third-party material

## Fredoka (font)

`library/fonts/fredoka/Fredoka-VF.ttf`, the variable font `Fredoka[wdth,wght].ttf`.
Copyright 2016 The Fredoka Project Authors (https://github.com/hafontia/Fredoka-One).
Licensed under the SIL Open Font License, Version 1.1; the licence text is `library/fonts/fredoka/OFL.txt`.
Source: https://github.com/google/fonts/tree/main/ofl/fredoka (the `sticker` graphics look uses it by default).

`library/fonts/fredoka/Fredoka-Bold.ttf` is a static instance of that variable font at wght=700 and wdth=100, generated with fontTools `varLib.instancer`; its family name stays "Fredoka" (the licence declares no Reserved Font Name) and it is under the same licence and `OFL.txt`. libass reads variable fonts only at their default (light) instance, so the burned captions of the sticker look use this file; the graphics layer (Chrome) uses the variable file for weights 600 and 700.
