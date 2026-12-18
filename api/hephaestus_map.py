"""TALOS-01 mapping control for the Talos pane LIDAR tab (Rick 2026-12-11: "so we can start mapping").

  GET  /api/hephaestus/map/status   {ok, running, maps: [names]}
  POST /api/hephaestus/map/start    start hep-mapping.service on the Jetson (lidar odometry + slam_toolbox)
  POST /api/hephaestus/map/stop     stop it (the unsaved map is gone)
  POST /api/hephaestus/map/save     save the map on the Jetson: ~/hep-data/maps/talos-YYYYMMDD-HHMM(.pgm .yaml .posegraph .data)

The mapping stack only reads /scan. Nothing here commands the robot.
"""
import os
import subprocess
import time

SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "LogLevel=ERROR", "jetson"]
ENV = dict(os.environ, PATH="/Users/rick/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin")


def _run(command, timeout):
    done = subprocess.run(SSH + [command], stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, env=ENV)
    return done.returncode, done.stdout.decode(errors="replace").strip(), done.stderr.decode(errors="replace").strip()


def _status():
    code, out, err = _run("systemctl is-active hep-mapping.service; ls -1t ~/hep-data/maps 2>/dev/null | grep .yaml$ | head -12", 12)
    lines = out.splitlines()
    if not lines:
        return {"ok": False, "reason": err[:160] or "the Jetson did not answer"}
    return {"ok": True, "running": lines[0] == "active", "maps": [n[:-5] for n in lines[1:]]}


def handle_get(handler, parsed, respond):
    try:
        return respond(handler, _status())
    except (subprocess.SubprocessError, OSError) as error:
        return respond(handler, {"ok": False, "reason": str(error)[:160]})


def handle_post(handler, parsed, body, respond):
    what = parsed.path.rsplit("/", 1)[-1]
    try:
        if what in ("start", "stop"):
            code, out, err = _run("sudo -n systemctl %s hep-mapping.service" % what, 25)
            if code:
                return respond(handler, {"ok": False, "reason": (err or out)[:160]})
            return respond(handler, _status())
        if what == "save":
            name = time.strftime("talos-%Y%m%d-%H%M")
            code, out, err = _run("~/hep-data/mapping-save.sh %s" % name, 40)
            if code:
                return respond(handler, {"ok": False, "reason": (out or err)[-160:]})
            return respond(handler, dict(_status(), saved=name))
    except (subprocess.SubprocessError, OSError) as error:
        return respond(handler, {"ok": False, "reason": str(error)[:160]})
    return respond(handler, {"ok": False, "error": "not found"}, status=404)
