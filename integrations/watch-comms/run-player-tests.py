from pathlib import Path
import subprocess,json,datetime
p=Path(__file__).resolve().parent
t=Path('/Users/rick/Documents/Codex/2026-10-29/task-3/outputs/android-build-tools')
java=t/'jdk/temurin-21.0.13+9/Contents/Home/bin/java'
libs=t/'compiler/2.2.10'
cp=':'.join(str(x) for x in sorted(libs.glob('*.jar')))
classes=p/'player-test/classes';classes.mkdir(parents=True,exist_ok=True)
cmd=[str(java),'-cp',cp,'org.jetbrains.kotlin.cli.jvm.K2JVMCompiler','-no-stdlib','-no-reflect','-classpath',cp,'-jvm-target','17','-d',str(classes)]
cmd += [str(x) for x in sorted((p/'core/src').glob('*.kt'))]+[str(x) for x in sorted((p/'player-test').glob('*.kt'))]+[str(p/'android/phone/src/main/java/biggy/comms/android/PhoneReplyPlayer.kt')]
c=subprocess.run(cmd,capture_output=True,text=True,timeout=60)
print(c.stdout+c.stderr)
assert c.returncode==0
r=subprocess.run([str(java),'-cp',str(classes)+':'+cp,'PlayerTestKt'],capture_output=True,text=True,timeout=30)
print(r.stdout+r.stderr)
(p/'PLAYER-TEST-RECEIPT.json').write_text(json.dumps({'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'compile_exit':c.returncode,'test_exit':r.returncode,'results':r.stdout,'production_changed':False},indent=2)+'\n')
assert r.returncode==0
