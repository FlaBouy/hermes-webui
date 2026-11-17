# Rollback — egs-camera-background-20260921T123338

Restore the backed-up **live** files. Do not use git `1e5275a0`.

```bash
LIVE=/Users/rick/hermes-webui
B=$LIVE/backups/egs-camera-background-20260921T123338
cp "$B/static/td-camera/viewer-overlay.js" "$LIVE/static/td-camera/viewer-overlay.js"
cp "$B/static/td-camera/viewer-overlay.css" "$LIVE/static/td-camera/viewer-overlay.css"
cp "$B/static/td-camera/viewer-composite.js" "$LIVE/static/td-camera/viewer-composite.js"
cp "$B/static/biggy-brand.js" "$LIVE/static/biggy-brand.js"
rm -f "$LIVE/static/td-camera/backgrounds/egs.jpg" "$LIVE/static/td-camera/backgrounds/SOURCE.txt"
```

Preimages: `PREIMAGES.json`. MediaPipe vendor was not changed. No service restart for this static rollback. Refresh the existing Biggy `:8790` tab after restore.
