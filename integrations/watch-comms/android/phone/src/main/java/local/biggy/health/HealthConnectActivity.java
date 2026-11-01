package local.biggy.health;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.widget.*;
import org.json.*;
import java.util.*;

/** Foreground-only candidate for the existing app. Not exported or auto-started. */
public final class HealthConnectActivity extends Activity {
    private static final int PERMISSIONS=8124;
    private static final String SAMSUNG="com.sec.android.app.shealth";
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final HealthEndpointClient client=new HealthEndpointClient();
    private final Map<ForegroundHealthReader.Metric,CheckBox> choices=new LinkedHashMap<>();
    private TextView status;private CheckBox purpose,sdkPurpose;private SamsungActivityBridge sdkBridge;private Spinner period;private Button connect;
    private ForegroundHealthReader.Cancellation reading;private SharedPreferences prefs;
    private List<ForegroundHealthReader.Metric> selected=List.of();private int index=0,days=7,generation=0;
    private String epoch;private boolean asking=false,busy=false;
    private long serverDateMillis=0,serverClockReceived=0;
    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        if(Build.VERSION.SDK_INT<34){var t=new TextView(this);t.setText("This Health connection requires Android 14 or later.");setContentView(t);return;}
        prefs=getSharedPreferences("health-connection-metadata-v1",MODE_PRIVATE);epoch=prefs.getString("admission_epoch",null);sdkBridge=new SamsungActivityBridge(this,prefs);
        var content=new LinearLayout(this);content.setOrientation(LinearLayout.VERTICAL);int p=(int)(16*getResources().getDisplayMetrics().density);content.setPadding(p,p,p,p);
        var title=new TextView(this);title.setText("Phone Health readings");title.setTextSize(20);content.addView(title);
        var explanation=new TextView(this);explanation.setText("Connect selected readings to your private Biggy Health dashboard. Heart rate uses Health Connect and stays separate from Oura. The direct Samsung Health option below reads BP and oxygen from Samsung Health itself; availability is checked after access is granted. ECG waveforms are not read.");content.addView(explanation);
        addChoice(content,ForegroundHealthReader.Metric.BLOOD_PRESSURE,"Blood pressure");addChoice(content,ForegroundHealthReader.Metric.HEART_RATE,"Heart rate");addChoice(content,ForegroundHealthReader.Metric.OXYGEN,"Blood oxygen");
        period=new Spinner(this);period.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,new String[]{"Last 7 days","Last 30 days"}));content.addView(period);
        var privacy=new Button(this);privacy.setText("How Biggy uses these readings");privacy.setOnClickListener(v->startActivity(new Intent(this,HealthPrivacyActivity.class)));content.addView(privacy);
        purpose=new CheckBox(this);purpose.setText("Send my selected readings to my private Biggy Health dashboard");purpose.setChecked(epoch!=null);content.addView(purpose);
        sdkPurpose=new CheckBox(this);sdkPurpose.setText("Read selected blood pressure and oxygen directly from Samsung Health and send them to my private Biggy Health dashboard");sdkPurpose.setChecked(prefs.getBoolean("sdk_source_purpose",false));content.addView(sdkPurpose);
        connect=new Button(this);connect.setText("Connect / Sync selected readings");connect.setOnClickListener(v->begin());content.addView(connect);
        var disconnect=new Button(this);disconnect.setText("Disconnect");disconnect.setOnClickListener(v->revoke(false));content.addView(disconnect);
        var delete=new Button(this);delete.setText("Disconnect and delete this phone's Biggy copy");delete.setOnClickListener(v->revoke(true));content.addView(delete);
        status=new TextView(this);status.setText("Not syncing. Android permissions and your Biggy connection choice are required.");content.addView(status);
        var scroll=new ScrollView(this);scroll.addView(content);setContentView(scroll);
    }
    private void addChoice(LinearLayout layout,ForegroundHealthReader.Metric metric,String text){var box=new CheckBox(this);box.setText(text);box.setChecked(true);if(epoch!=null||prefs.getBoolean("sdk_source_purpose",false))box.setChecked(prefs.getStringSet("metrics",Set.of()).contains(metric.name())||(prefs.getBoolean("sdk_source_purpose",false)&&prefs.getStringSet("sdk_metrics",Set.of()).contains(metric.name())));choices.put(metric,box);layout.addView(box);}
    private void report(String text){if(status!=null)status.setText(text);}
    private void stopWork(){generation++;busy=false;if(reading!=null){reading.cancel();reading=null;}client.cancel();if(sdkBridge!=null)sdkBridge.cancel();if(connect!=null)connect.setEnabled(true);}
    private void begin(){
        if(busy||!purpose.isChecked()){report("Choose whether to send these readings before connecting.");return;}
        selected=new ArrayList<>();for(var e:choices.entrySet())if(e.getValue().isChecked())selected.add(e.getKey());
        if(selected.isEmpty()){report("Select at least one reading type.");return;}
        days=period.getSelectedItemPosition()==0?7:30;busy=true;connect.setEnabled(false);generation++;
        final int g=generation;
        if(sdkPurpose.isChecked()){
            var direct=new ArrayList<SamsungDirectFeed.Selection>();
            for(var m:selected)if(m!=ForegroundHealthReader.Metric.HEART_RATE)direct.add(new SamsungDirectFeed.Selection(m==ForegroundHealthReader.Metric.BLOOD_PRESSURE?SamsungDirectReader.Metric.BLOOD_PRESSURE:SamsungDirectReader.Metric.OXYGEN,SAMSUNG));
            if(!direct.isEmpty()){
                selected.removeIf(m->m!=ForegroundHealthReader.Metric.HEART_RATE);
                var directNames=new HashSet<String>();for(var x:direct)directNames.add(x.metric==SamsungDirectReader.Metric.BLOOD_PRESSURE?"BLOOD_PRESSURE":"OXYGEN");
                prefs.edit().putBoolean("sdk_source_purpose",true).putStringSet("sdk_metrics",directNames).apply();
                report("Checking selected Samsung Health access…");
                sdkBridge.syncFromOwnerGesture(direct,days,true,(state,count)->{
                    if(g!=generation)return;
                    if(!state.equals("selected_direct_feeds_acknowledged")){stopWork();report("Direct Samsung Health sync stopped: "+state+". Acknowledged feeds: "+count+". Existing readings were preserved.");return;}
                    if(selected.isEmpty()){stopWork();report("Selected direct phone feeds acknowledged. View Health for actual availability and coverage.");return;}
                    beginHealthConnect(g);
                });return;
            }
        }
        prefs.edit().remove("sdk_source_purpose").remove("sdk_metrics").apply();
        beginHealthConnect(g);
    }
    private void beginHealthConnect(int g){
        if(g!=generation)return;
        if(!ForegroundHealthReader.available(this)){stopWork();report("Health Connect is unavailable. Any earlier direct-feed acknowledgment remains valid.");return;}
        if(ForegroundHealthReader.missingPermissions(this,new HashSet<>(selected)).length>0){
            asking=true;ForegroundHealthReader.requestFromOwnerGesture(this,new HashSet<>(selected),PERMISSIONS);
        }else syncOrAdmit(g);
    }
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] results){
        super.onRequestPermissionsResult(code,permissions,results);if(code!=PERMISSIONS)return;asking=false;int g=generation;
        // Native permission callback may precede window focus. Never bypass foreground.
        afterPermissionFocus(g,10);
    }
    private void afterPermissionFocus(int g,int attempts){
        if(g!=generation||isFinishing())return;
        if(!hasWindowFocus()&&attempts>0){handler.postDelayed(()->afterPermissionFocus(g,attempts-1),100);return;}
        if(!hasWindowFocus()||ForegroundHealthReader.missingPermissions(this,new HashSet<>(selected)).length>0){if(epoch!=null)revoke(false);else stopWork();report("Selected Android permissions were not granted. No readings sent; any server revocation still needs acknowledgment.");return;}
        syncOrAdmit(g);
    }
    private void syncOrAdmit(int g){
        var names=new HashSet<String>();for(var m:selected)names.add(m.name());
        if(epoch==null||!names.equals(prefs.getStringSet("metrics",Set.of()))){admit(g);return;}
        report("Checking existing Health connection…");
        client.status(r->runOnUiThread(()->{
            if(g!=generation)return;
            if(r==null||r.has("error_code")){stopWork();report("Health connection unavailable: "+(r==null?"network_or_response_unavailable":r.optString("error_code"))+". Existing consent was not changed.");return;}
            if(!r.optBoolean("health_admitted",false)||!epoch.equals(r.optString("admission_epoch"))){
                epoch=null;prefs.edit().remove("admission_epoch").remove("metrics").apply();purpose.setChecked(false);stopWork();report("Health connection was revoked or changed. Choose Connect to enable it again.");return;
            }
            if(!captureClock(r))return;index=0;next(g);
        }));
    }
    private void admit(int g){
        try{
            var metrics=new JSONArray();for(var m:selected)metrics.put(m.key);
            var d=new JSONObject().put("origin_package",SAMSUNG).put("metrics",metrics).put("purpose_accepted",true);
            report("Connecting selected readings…");client.post("consent",d,r->runOnUiThread(()->{
                if(g!=generation)return;
                if(r==null||r.has("error_code")){stopWork();report("Private Health connection unavailable: "+(r==null?"network_or_response_unavailable":r.optString("error_code"))+". No readings sent.");return;}
                try{epoch=r.getString("admission_epoch");var names=new HashSet<String>();for(var m:selected)names.add(m.name());prefs.edit().putString("admission_epoch",epoch).putStringSet("metrics",names).apply();if(!captureClock(r))return;index=0;next(g);}
                catch(JSONException rejected){stopWork();report("Health admission was refused.");}
            }));
        }catch(JSONException rejected){stopWork();report("Connection could not be prepared.");}
    }
    private boolean captureClock(JSONObject response){
        try{serverDateMillis=response.getLong("server_date_epoch_ms");serverClockReceived=response.getLong("server_date_received_elapsed_ms");
            ForegroundHealthReader.trustedWindowEnd(serverDateMillis,serverClockReceived,android.os.SystemClock.elapsedRealtime(),java.time.Instant.now());return true;
        }catch(Exception invalid){stopWork();report("Trusted Biggy clock unavailable or stale. No further readings sent.");return false;}
    }
    private void next(int g){
        if(g!=generation)return;
        if(index>=selected.size()){busy=false;connect.setEnabled(true);report("Selected phone feeds synced. View Biggy Health for availability and coverage.");return;}
        var metric=selected.get(index);report("Reading selected phone feed…");
        final java.time.Instant queryEnd;
        try{queryEnd=ForegroundHealthReader.trustedWindowEnd(serverDateMillis,serverClockReceived,android.os.SystemClock.elapsedRealtime(),java.time.Instant.now());}
        catch(IllegalArgumentException invalid){stopWork();report("Trusted Biggy clock unavailable or stale. No further readings sent.");return;}
        reading=ForegroundHealthReader.read(this,metric,SAMSUNG,days,queryEnd,result->{
            if(g!=generation)return;reading=null;
            if(!Set.of("read_complete","deadline_incomplete","page_bound_incomplete","sample_bound_incomplete").contains(result.state)){
                if(result.state.contains("permission"))revoke(false);else{stopWork();report("Health read stopped: "+result.state+". Existing Biggy readings were preserved.");}return;
            }
            try{
                var body=new JSONObject().put("batch_id",UUID.randomUUID().toString()).put("admission_epoch",epoch).put("export",result.exportForAuthenticatedIngest());
                report(result.complete?"Sending selected readings…":"Sending partial readings; coverage will be marked incomplete…");
                client.post("snapshot",body,r->runOnUiThread(()->{
                    if(g!=generation)return;
                    if(r==null||!r.optBoolean("accepted",false)){stopWork();report("Health upload not acknowledged: "+(r==null?"network_or_response_unavailable":r.optString("error_code","request_refused"))+". Do not assume readings arrived.");return;}
                    if(!captureClock(r))return;index++;next(g);
                }));
            }catch(JSONException rejected){stopWork();report("Sync could not be prepared.");}
        });
    }
    private void revoke(boolean delete){
        stopWork();purpose.setChecked(false);sdkPurpose.setChecked(false);prefs.edit().remove("sdk_source_purpose").remove("sdk_metrics").apply();
        final int g=generation;busy=true;connect.setEnabled(false);
        String target=epoch!=null?epoch:prefs.getString("retained_epoch",null);
        if(target==null){revokeDirect(g,delete,true);return;}
        final String retained=target;
        try{client.post("revoke",new JSONObject().put("admission_epoch",target).put("delete_data",delete),r->runOnUiThread(()->{
            if(g!=generation)return;
            boolean acknowledged=r!=null&&r.optBoolean("revoked",false);
            if(acknowledged){epoch=null;var edit=prefs.edit().remove("admission_epoch").remove("metrics");if(delete)edit.remove("retained_epoch");else edit.putString("retained_epoch",retained);edit.apply();}
            revokeDirect(g,delete,acknowledged);
        }));}catch(JSONException ignored){revokeDirect(g,delete,false);}
    }
    private void revokeDirect(int g,boolean delete,boolean hcAcknowledged){
        sdkBridge.revoke(delete,(state,count)->{
            if(g!=generation)return;
            busy=false;connect.setEnabled(true);
            if(hcAcknowledged&&state.equals("sdk_revoked"))report(delete?"Disconnected. This phone's Biggy copy was deleted.":"Disconnected. No further phone feed is admitted.");
            else report("Local sync stopped. Server revocation or deletion is unconfirmed. Health Connect: "+(hcAcknowledged?"acknowledged":"unconfirmed")+"; direct Samsung Health: "+state+". Retry Disconnect or Delete when connected.");
        });
    }
    @Override public void onResume(){super.onResume();if(Build.VERSION.SDK_INT>=34&&epoch!=null&&!busy&&!asking&&prefs!=null&&!sdkBridge.isPermissionPending()){var old=new HashSet<ForegroundHealthReader.Metric>();for(var name:prefs.getStringSet("metrics",Set.of()))try{old.add(ForegroundHealthReader.Metric.valueOf(name));}catch(IllegalArgumentException ignored){}if(!old.isEmpty()&&ForegroundHealthReader.missingPermissions(this,old).length>0)revoke(false);}}
    @Override public void onStop(){super.onStop();if(Build.VERSION.SDK_INT>=34&&!asking&&!sdkBridge.isPermissionPending())stopWork();}
    @Override public void onDestroy(){handler.removeCallbacksAndMessages(null);if(Build.VERSION.SDK_INT>=34)stopWork();client.close();if(sdkBridge!=null)sdkBridge.close();super.onDestroy();}
}
