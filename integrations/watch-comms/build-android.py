from pathlib import Path
import os,subprocess,json,hashlib
p=Path(__file__).resolve().parent;t=Path('/Users/rick/Documents/Codex/2026-10-29/task-3/outputs/android-build-tools');env=dict(os.environ)
for k in ['JAVA_TOOL_OPTIONS','JDK_JAVA_OPTIONS','_JAVA_OPTIONS','GRADLE_OPTS','JAVA_OPTS','CLASSPATH']:env.pop(k,None)
env.update(JAVA_HOME=str(t/'jdk/temurin-21.0.13+9/Contents/Home'),ANDROID_HOME=str(t/'sdk'),ANDROID_SDK_ROOT=str(t/'sdk'),ANDROID_USER_HOME=str(t/'android-user-home'),GRADLE_USER_HOME=str(t/'gradle-user-home'),TMPDIR='/tmp')
def inputs():
 return {str(f.relative_to(p)):hashlib.sha256(f.read_bytes()).hexdigest() for root in [p/'core/src',p/'android/shared/src',p/'android/phone/src',p/'android/wear/src'] for f in sorted(root.rglob('*')) if f.is_file()}
before=inputs()
cmd=[str(t/'gradle/gradle-9.1.0/bin/gradle'),'--offline','--no-daemon','--console=plain',':phone:assembleRelease',':wear:assembleRelease']
with (p/'android-build.log').open('w') as log:r=subprocess.run(cmd,cwd=p/'android',env=env,stdout=log,stderr=subprocess.STDOUT,timeout=180)
(p/'android-build-receipt.json').write_text(json.dumps({'exit':r.returncode,'command':cmd,'compile_only':False,'unsigned_only':True,'installed':False,'source_inputs':before,'sources_unchanged_during_build':before==inputs()},indent=2)+'\n')
print((p/'android-build.log').read_text()[-2500:])

if r.returncode or before!=inputs():raise SystemExit(r.returncode or 1)
