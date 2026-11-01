package local.biggy.health;

import android.app.Activity;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;
import com.samsung.android.sdk.health.data.HealthDataService;
import com.samsung.android.sdk.health.data.HealthDataStore;
import com.samsung.android.sdk.health.data.permission.AccessType;
import com.samsung.android.sdk.health.data.permission.Permission;
import com.samsung.android.sdk.health.data.request.DataTypes;
import com.samsung.android.sdk.health.data.response.AsyncSingleFuture;
import java.util.*;
import org.json.*;

/** Same-activity foreground adapter. Native permission UI only follows Connect. */
public final class SamsungActivityBridge implements AutoCloseable {
 public interface Done { void done(String state, int acknowledged); }
 private final Activity activity;
 private final SharedPreferences prefs;
 private final Handler handler=new Handler(Looper.getMainLooper());
 private final SamsungEndpointClient endpoint=new SamsungEndpointClient();
 private SamsungDirectFeed feed;
 private AsyncSingleFuture<?> permission;
 private boolean permissionPending;
 private int generation;
 public SamsungActivityBridge(Activity a, SharedPreferences p){activity=a;prefs=p;}
 public boolean isPermissionPending(){return permissionPending;}
 public boolean hasServerState(){return prefs.getBoolean("sdk_server_state_possible",false);}
 private boolean current(int g){return g==generation&&!activity.isFinishing()&&!activity.isDestroyed();}
 public void syncFromOwnerGesture(List<SamsungDirectFeed.Selection> selected,int days,boolean approved,Done done){
  cancel();final int g=generation;
  if(!approved||!activity.hasWindowFocus()||selected.isEmpty()){done.done("source_purpose_or_foreground_required",0);return;}
  final HealthDataStore store;final Set<Permission> wanted=new HashSet<>();
  for(var x:selected)wanted.add(Permission.of(x.metric==SamsungDirectReader.Metric.BLOOD_PRESSURE?DataTypes.BLOOD_PRESSURE:DataTypes.BLOOD_OXYGEN,AccessType.READ));
  SamsungSDKDiagnostic.Phase phase=SamsungSDKDiagnostic.Phase.STORE_CREATE;
  try{
   store=HealthDataService.getStore(activity);
   phase=SamsungSDKDiagnostic.Phase.PERMISSION_QUERY_SETUP;
   permission=store.getGrantedPermissionsAsync(wanted);
   @SuppressWarnings("unchecked") var check=(AsyncSingleFuture<Set<Permission>>)permission;
   check.setCallback(activity.getMainExecutor(),granted->{
    if(!current(g))return;
    if(granted.containsAll(wanted)){read(g,store,selected,days,done);return;}
    // This is still the explicit owner Connect operation, never onResume.
    if(!activity.hasWindowFocus()){done.done("foreground_required",0);return;}
    permissionPending=true;
    try{var request=store.requestPermissionsAsync(wanted,activity);permission=request;
     request.setCallback(activity.getMainExecutor(),result->{if(!current(g))return;permissionPending=false;
      if(!result.containsAll(wanted)){done.done("sdk_read_permission_not_granted",0);return;}
      afterFocus(g,20,()->read(g,store,selected,days,done),done);
     },error->{if(current(g)){permissionPending=false;done.done("sdk_permission_unavailable",0);}});
    }catch(Exception denied){permissionPending=false;done.done("sdk_permission_unavailable",0);}
   },error->{if(current(g))done.done(SamsungSDKDiagnostic.state(SamsungSDKDiagnostic.Phase.PERMISSION_QUERY_CALLBACK,error),0);});
  }catch(Exception unavailable){done.done(SamsungSDKDiagnostic.state(phase,unavailable),0);}
 }
 private void afterFocus(int g,int attempts,Runnable action,Done done){
  if(!current(g))return;
  if(activity.hasWindowFocus()){action.run();return;}
  if(attempts==0){done.done("foreground_required",0);return;}
  handler.postDelayed(()->afterFocus(g,attempts-1,action,done),100);
 }
 private void read(int g,HealthDataStore store,List<SamsungDirectFeed.Selection> selected,int days,Done done){
  if(!current(g))return;
  prefs.edit().putBoolean("sdk_server_state_possible",true).apply();
  feed=new SamsungDirectFeed();
  feed.syncFromOwnerGesture(activity,store,selected,days,true,(state,count)->{
   if(!current(g))return;
   // Retain admission metadata for later Delete, including after Disconnect.
   endpoint.status(result->activity.runOnUiThread(()->{if(!current(g))return;cacheAdmissions(result);done.done(state,count);}));
  });
 }
 private void cacheAdmissions(JSONObject result){
  if(result==null||result.has("error_code"))return;
  JSONArray entries=result.optJSONArray("admissions");if(entries==null)return;
  try{
   JSONObject epochs=new JSONObject(prefs.getString("sdk_admission_epochs","{}"));
   for(int i=0;i<entries.length();i++){JSONObject entry=entries.getJSONObject(i);epochs.put(entry.getString("origin_package"),entry.getString("admission_epoch"));}
   // Bound private metadata. Failure leaves the server-state marker for reconciliation.
   if(epochs.length()>32)return;
   prefs.edit().putString("sdk_admission_epochs",epochs.toString()).apply();
  }catch(JSONException ignored){/* no raw response logging */}
 }
 public void revoke(boolean delete,Done done){
  cancel();final int g=generation;
  if(!hasServerState()){done.done("sdk_revoked",0);return;}
  endpoint.status(result->activity.runOnUiThread(()->{
   if(!current(g))return;
   if(result==null||result.has("error_code")){done.done("sdk_revocation_unconfirmed",0);return;}
   cacheAdmissions(result);
   try{JSONObject cached=new JSONObject(prefs.getString("sdk_admission_epochs","{}"));List<String> epochs=new ArrayList<>();var keys=cached.keys();while(keys.hasNext())epochs.add(cached.getString(keys.next()));revokeNext(g,epochs,0,delete,done);}
   catch(JSONException ignored){done.done("sdk_revocation_unconfirmed",0);}
  }));
 }
 private void revokeNext(int g,List<String> epochs,int index,boolean delete,Done done){
  if(!current(g))return;
  if(index==epochs.size()){
   // Keep epochs after Disconnect so a later Delete can remove retained data.
   if(delete)prefs.edit().remove("sdk_admission_epochs").remove("sdk_server_state_possible").apply();
   done.done("sdk_revoked",index);return;
  }
  try{endpoint.post("revoke",new JSONObject().put("admission_epoch",epochs.get(index)).put("delete_data",delete),result->activity.runOnUiThread(()->{
   if(!current(g))return;
   if(result==null||!result.optBoolean("revoked",false)){done.done("sdk_revocation_unconfirmed",index);return;}
   revokeNext(g,epochs,index+1,delete,done);
  }));}catch(JSONException ignored){done.done("sdk_revocation_unconfirmed",index);}
 }
 public void cancel(){generation++;permissionPending=false;handler.removeCallbacksAndMessages(null);if(permission!=null){permission.cancel(true);permission=null;}if(feed!=null){feed.close();feed=null;}endpoint.cancel();}
 @Override public void close(){cancel();endpoint.close();}
}
