package local.biggy.health;

import android.app.Activity;
import android.content.Context;
import android.content.pm.PackageManager;
import android.health.connect.*;
import android.health.connect.datatypes.*;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.OutcomeReceiver;
import java.time.Instant;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.Executor;
import java.util.concurrent.atomic.AtomicBoolean;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Isolated Android14+ read-only candidate. No service, network, storage or logging.
 * Call only while the owner is using the foreground Health screen. No automatic
 * permission requests. Data leaves this class only through the supplied callback.
 * Integrator must lifecycle-cancel reads and supply authenticated ingest separately.
 */
public final class ForegroundHealthReader {
    public enum Metric {
        BLOOD_PRESSURE("blood_pressure", "mmHg", HealthPermissions.READ_BLOOD_PRESSURE),
        HEART_RATE("current_hr", "bpm", HealthPermissions.READ_HEART_RATE),
        OXYGEN("oxygen_saturation", "%", HealthPermissions.READ_OXYGEN_SATURATION);
        final String key, unit, permission;
        Metric(String k,String u,String p){key=k;unit=u;permission=p;}
    }
    public interface Completion { void finished(Result result); }
    public interface Cancellation { void cancel(); }
    public static final class Result {
        public final String state;
        public final boolean complete;
        public final int sampleCount;
        // Sensitive body is never included in toString/logging. Caller owns custody.
        private final JSONObject body;
        private Result(String s,boolean c,int n,JSONObject b){state=s;complete=c;sampleCount=n;body=b;}
        public JSONObject exportForAuthenticatedIngest(){return body;}
        @Override public String toString(){return "HealthReadResult(state="+state+",complete="+complete+",count="+sampleCount+")";}
    }
    public static boolean available(Context context){
        return Build.VERSION.SDK_INT>=34 && context.getSystemService(HealthConnectManager.class)!=null;
    }
    public static String[] missingPermissions(Context context,Set<Metric> metrics){
        List<String> missing=new ArrayList<>();
        for(Metric m:metrics)if(context.checkSelfPermission(m.permission)!=PackageManager.PERMISSION_GRANTED)missing.add(m.permission);
        return missing.toArray(new String[0]);
    }
    /** Invoke from an explicit owner Connect gesture, never from construction/read. */
    public static void requestFromOwnerGesture(Activity activity,Set<Metric> metrics,int requestCode){
        if(!available(activity)||activity.isFinishing()||!activity.hasWindowFocus())throw new IllegalStateException("foreground_provider_required");
        String[] missing=missingPermissions(activity,metrics);
        if(missing.length>0)activity.requestPermissions(missing,requestCode);
    }
    /** Lower-bound query clock from authenticated HTTPS Date only. Never a device-clock fallback. */
    public static Instant trustedWindowEnd(long dateMillis,long receivedElapsed,long nowElapsed,Instant deviceNow){
        if(dateMillis<=0)throw new IllegalArgumentException("trusted_server_clock_missing");
        if(receivedElapsed<0||nowElapsed<receivedElapsed||nowElapsed-receivedElapsed>120000)throw new IllegalArgumentException("trusted_server_clock_stale");
        Instant end=Instant.ofEpochSecond(Math.floorDiv(dateMillis,1000));
        long distance=Duration.between(end,Objects.requireNonNull(deviceNow)).toMillis();
        if(distance < -120000 || distance > 180000)throw new IllegalArgumentException("trusted_server_clock_invalid");
        return end;
    }
    /** No background access. Exact origin chosen by owner/source qualification. */
    public static Cancellation read(Activity activity,Metric metric,String origin,int days,Instant queryEnd,Completion completion){
        if(Looper.myLooper()!=Looper.getMainLooper())throw new IllegalStateException("main_thread_required");
        Objects.requireNonNull(completion);Objects.requireNonNull(metric);
        if(!Set.of(7,30,90).contains(days)||origin==null||!origin.matches("[A-Za-z0-9_]+(?:\\.[A-Za-z0-9_]+)+"))throw new IllegalArgumentException("bounded_origin_window_required");
        AtomicBoolean done=new AtomicBoolean(false);
        if(!available(activity)||activity.isFinishing()||!activity.hasWindowFocus()){
            completion.finished(new Result("foreground_provider_unavailable",false,0,null));return ()->{};
        }
        if(missingPermissions(activity,Set.of(metric)).length>0){completion.finished(new Result("permission_required",false,0,null));return ()->{};}
        // String constant avoids resolving newer extension APIs on base API34.
        if(days>30 && activity.checkSelfPermission("android.permission.health.READ_HEALTH_DATA_HISTORY")!=PackageManager.PERMISSION_GRANTED){
            completion.finished(new Result("history_permission_required",false,0,null));return ()->{};
        }
        HealthConnectManager manager=activity.getSystemService(HealthConnectManager.class);
        Instant end=Objects.requireNonNull(queryEnd),start=end.minus(Duration.ofDays(days));
        Reader reader=new Reader(activity,manager,metric,origin,days,start,end,completion,done);
        reader.handler.postDelayed(reader.timeout,40000);
        if(metric==Metric.BLOOD_PRESSURE)reader.page(BloodPressureRecord.class,-1);
        else if(metric==Metric.HEART_RATE)reader.page(HeartRateRecord.class,-1);
        else reader.page(OxygenSaturationRecord.class,-1);
        return ()->reader.handler.post(()->reader.finish("cancelled",false));
    }
    private static final class Reader {
        final Activity activity;final HealthConnectManager manager;final Metric metric;final String origin;
        final int days;final Instant start,end;final Completion completion;final AtomicBoolean done;
        final Handler handler=new Handler(Looper.getMainLooper());final JSONArray rows=new JSONArray();
        final Set<Long> tokens=new HashSet<>();final Set<String> keys=new HashSet<>();
        final Runnable timeout=()->finish("deadline_incomplete",false);int pages=0;
        Reader(Activity a,HealthConnectManager m,Metric me,String o,int d,Instant s,Instant e,Completion c,AtomicBoolean b){activity=a;manager=m;metric=me;origin=o;days=d;start=s;end=e;completion=c;done=b;}
        void finish(String state,boolean complete){
            if(!done.compareAndSet(false,true))return;handler.removeCallbacks(timeout);
            JSONObject body=null;
            try{body=new JSONObject().put("schema","biggy.phone-health-export.v1").put("transport","health_connect")
                .put("origin_package",origin).put("metric",metric.key).put("window_days",days)
                .put("start",start.toString()).put("end",end.toString()).put("complete",complete)
                .put("state",state).put("rows",rows);}
            catch(JSONException impossible){state="serialization_failed";complete=false;}
            completion.finished(new Result(state,complete,rows.length(),body));
        }
        <T extends android.health.connect.datatypes.Record> void page(Class<T> type,long token){
            if(done.get())return;
            if(activity.isFinishing()||!activity.hasWindowFocus()){finish("foreground_lost_incomplete",false);return;}
            if(missingPermissions(activity,Set.of(metric)).length>0){finish("permission_revoked_incomplete",false);return;}
            if(pages>=4){finish("page_bound_incomplete",false);return;}
            pages++;
            ReadRecordsRequestUsingFilters.Builder<T> builder=new ReadRecordsRequestUsingFilters.Builder<>(type)
                .addDataOrigins(new DataOrigin.Builder().setPackageName(origin).build()).setPageSize(1000).setAscending(true)
                .setTimeRangeFilter(new TimeInstantRangeFilter.Builder().setStartTime(start).setEndTime(end).build());
            if(token!=-1)builder.setPageToken(token);
            try{
                manager.readRecords(builder.build(),activity.getMainExecutor(),new OutcomeReceiver<ReadRecordsResponse<T>,HealthConnectException>(){
                    @Override public void onResult(ReadRecordsResponse<T> response){
                        if(done.get())return;
                        if(activity.isFinishing()||!activity.hasWindowFocus()||missingPermissions(activity,Set.of(metric)).length>0){finish("foreground_or_permission_lost_incomplete",false);return;}
                        try{
                            for(T record:response.getRecords()){
                                if(!record.getMetadata().getDataOrigin().getPackageName().equals(origin))throw new IllegalArgumentException();
                                if(record instanceof BloodPressureRecord){BloodPressureRecord bp=(BloodPressureRecord)record;
                                    append(record,bp.getTime(),new JSONObject().put("systolic",bounded(bp.getSystolic().getInMillimetersOfMercury(),1,500)).put("diastolic",bounded(bp.getDiastolic().getInMillimetersOfMercury(),1,500)));}
                                else if(record instanceof OxygenSaturationRecord){OxygenSaturationRecord o=(OxygenSaturationRecord)record;append(record,o.getTime(),bounded(o.getPercentage().getValue(),0,100));}
                                else if(record instanceof HeartRateRecord)for(HeartRateRecord.HeartRateSample sample:((HeartRateRecord)record).getSamples())append(record,sample.getTime(),bounded(sample.getBeatsPerMinute(),1,300));
                            }
                        }catch(BoundReached bound){finish("sample_bound_incomplete",false);return;}
                        catch(Exception rejected){finish("source_shape_rejected_incomplete",false);return;}
                        long next=response.getNextPageToken();
                        if(next==-1){finish("read_complete",true);return;}
                        if(!tokens.add(next)){finish("pagination_rejected_incomplete",false);return;}
                        page(type,next);
                    }
                    @Override public void onError(HealthConnectException failure){
                        int code=failure.getErrorCode();String category=switch(code){case 2->"internal";case 3->"invalid_argument";case 4->"io";case 5->"security";case 6->"remote";case 7->"rate_limit";case 8->"sync_in_progress";case 9->"unsupported";default->"unknown";};
                        finish("platform_"+category+"_incomplete",false);
                    }
                });
            }catch(SecurityException denied){finish("permission_revoked_incomplete",false);}
            catch(RuntimeException rejected){finish("platform_read_unavailable_incomplete",false);}
        }
        void append(android.health.connect.datatypes.Record record,Instant time,Object value)throws JSONException{
            if(time.isBefore(start)||!time.isBefore(end))return;
            Metadata m=record.getMetadata();String id=m.getId();
            if(id==null||id.isEmpty()||id.length()>512)throw new IllegalArgumentException();
            String key=id+"/"+time.toString()+"/"+m.getLastModifiedTime().toString();
            if(!keys.add(key))return;
            if(rows.length()>=5000)throw new BoundReached();
            rows.put(new JSONObject().put("transport","health_connect").put("origin_package",origin).put("metric",metric.key)
                .put("provider_record_id",id).put("revision",Math.max(0,m.getLastModifiedTime().toEpochMilli()))
                .put("measured_at",time.toString()).put("unit",metric.unit).put("value",value));
        }
    }
    private static double bounded(double v,double low,double high){if(!Double.isFinite(v)||v<low||v>high)throw new IllegalArgumentException();return v;}
    private static final class BoundReached extends RuntimeException { private static final long serialVersionUID=1L; }
}
