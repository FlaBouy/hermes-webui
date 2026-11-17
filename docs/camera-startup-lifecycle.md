# Camera startup and teardown

The lower-left Vision → Camera preview uses the existing Smedley OBSBOT feed.
This correction preserves camera authentication and background handling.

- A failed startup removes its empty feed box and clears preview state.
- Stop can cancel a startup before the compositor or viewing lease is ready.
- Closing settings cancels a pending startup. Closing settings while viewing
  still hides settings only, preserving the existing independent live feed.
- Late completion of a canceled startup releases only its own viewing lease.
- Stopping clears any pending drag/resize state before reopening.
- Page teardown honors the request to avoid restoring focus.
- Closing a preview clears its local state immediately, before awaiting the
  server release, so it cannot remove a subsequently reopened feed.

Run the isolated JavaScript lifecycle tests without a browser:

```sh
node tests/test_td_camera_lifecycle.cjs static/td-camera/viewer-overlay.js
```

These tests cover DOM ownership, request ordering and timer cleanup in a small
DOM harness. They do not verify a real camera image or owner acceptance.
