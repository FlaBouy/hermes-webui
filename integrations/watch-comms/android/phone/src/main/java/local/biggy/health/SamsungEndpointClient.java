package local.biggy.health;
import java.net.URL;
import javax.net.ssl.HttpsURLConnection;
import java.nio.charset.StandardCharsets;
import java.io.ByteArrayOutputStream;
import java.util.Set;
import java.util.concurrent.*;
import org.json.JSONObject;

/** Existing Serve/TLS owner-device identity. No credentials or new trust headers. */
final class SamsungEndpointClient implements AutoCloseable {
    // Exact origin from existing companion ExistingBiggyEndpoint. No voice route.
    static final String ORIGIN="https://smedley.tail061f03.ts.net:8790";
    static final String PREFIX=ORIGIN+"/api/biggy/health/phone/samsung-";
    interface Reply { void done(JSONObject metadata); }
    private final ExecutorService io=Executors.newSingleThreadExecutor();
    private final Set<HttpsURLConnection> active=ConcurrentHashMap.newKeySet();
    private volatile boolean closed=false;
    void post(String op,JSONObject body,Reply reply){ request(op,body,reply); }
    void status(Reply reply){ request("status",null,reply); }
    private void request(String op,JSONObject body,Reply reply){
        if(!Set.of("consent","snapshot","revoke","status").contains(op))throw new IllegalArgumentException();
        if(closed){reply.done(null);return;}
        io.execute(()->{
            HttpsURLConnection c=null;JSONObject result=null;
            try{
                if(closed)return;
                final long deadline=System.nanoTime()+20000000000L;
                byte[] bytes=body==null?new byte[0]:body.toString().getBytes(StandardCharsets.UTF_8);
                if(bytes.length>2*1024*1024)throw new IllegalArgumentException();
                c=(HttpsURLConnection)new URL(PREFIX+op).openConnection();active.add(c);
                c.setUseCaches(false);c.setInstanceFollowRedirects(false);c.setConnectTimeout(5000);c.setReadTimeout(15000);
                c.setRequestMethod(body==null?"GET":"POST");c.setDoOutput(body!=null);c.setRequestProperty("Content-Type","application/json");
                c.setRequestProperty("Cache-Control","no-cache");c.setRequestProperty("Origin",ORIGIN);c.setRequestProperty("Accept","application/json");if(body!=null)c.setFixedLengthStreamingMode(bytes.length);
                if(body!=null)try(var output=c.getOutputStream()){output.write(bytes);}
                int status=c.getResponseCode();
                if(status!=200){
                    String code="request_refused";
                    try(var error=c.getErrorStream();var output=new ByteArrayOutputStream()){
                        if(error!=null){byte[] block=new byte[1024];int n;while(true){long left=(deadline-System.nanoTime())/1000000;if(left<=0)throw new IllegalStateException();c.setReadTimeout((int)Math.min(15000,Math.max(1,left)));n=error.read(block);if(n==-1)break;if(output.size()+n>4096)break;output.write(block,0,n);}String supplied=new JSONObject(output.toString(StandardCharsets.UTF_8)).optString("error_code","");
                        if(Set.of("snapshot_window_rejected","sample_identity_time_rejected","schema_rejected","export_contract_rejected","mixed_source_rejected","source_value_rejected","paired_bp_required","health_admission_expired_or_revoked","unadmitted_source_metric","rate_limited","body_deadline","stored_revision_conflict","batch_identity_conflict").contains(supplied))code=supplied;}
                    }catch(Exception ignored){}
                    if(!closed)reply.done(new JSONObject().put("health_http_status",status).put("error_code",code));return;
                }
                try(var input=c.getInputStream();var output=new ByteArrayOutputStream()){
                    byte[] block=new byte[2048];int n;
                    while(true){long left=(deadline-System.nanoTime())/1000000;if(left<=0)throw new IllegalStateException();c.setReadTimeout((int)Math.min(15000,Math.max(1,left)));n=input.read(block);if(n==-1)break;if(output.size()+n>16384)throw new IllegalStateException();output.write(block,0,n);}
                    result=new JSONObject(output.toString(StandardCharsets.UTF_8));
                    long serverDate=c.getHeaderFieldDate("Date",0L);
                    if(serverDate<=0)result=new JSONObject().put("health_http_status",200).put("error_code","trusted_server_clock_missing");
                    else result.put("server_date_epoch_ms",serverDate).put("server_date_received_elapsed_ms",android.os.SystemClock.elapsedRealtime());
                }
            }catch(Exception ignored){/* No body, health value, identity or exception log. */}
            finally{if(c!=null){active.remove(c);c.disconnect();}}
            if(!closed)reply.done(result);
        });
    }
    void cancel(){
        var pending=active.toArray(new HttpsURLConnection[0]);active.clear();
        Thread t=new Thread(()->{for(var c:pending)c.disconnect();},"health-http-cancel");t.setDaemon(true);t.start();
    }
    @Override public void close(){closed=true;cancel();io.shutdownNow();}
}
