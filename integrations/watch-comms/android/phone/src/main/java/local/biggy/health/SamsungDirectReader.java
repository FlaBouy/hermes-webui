package local.biggy.health;
import android.app.Activity;
import android.os.Handler;
import android.os.Looper;
import com.samsung.android.sdk.health.data.HealthDataStore;
import com.samsung.android.sdk.health.data.data.HealthDataPoint;
import com.samsung.android.sdk.health.data.data.entries.OxygenSaturation;
import com.samsung.android.sdk.health.data.permission.*;
import com.samsung.android.sdk.health.data.request.*;
import com.samsung.android.sdk.health.data.response.*;
import java.time.*;
import java.util.*;
import java.util.concurrent.atomic.AtomicBoolean;
/** Existing-app foreground adapter; no permission request, network, storage or auto-start. */
public final class SamsungDirectReader {
 private SamsungDirectReader(){}
 public enum Metric { BLOOD_PRESSURE, OXYGEN }
 public interface Cancellation {void cancel();}
 public interface Completion {void finished(Result result);}
 public static final class Result {
  public final Metric metric;public final String state;public final boolean complete;public final List<SamsungDirectSamples.Row> rows;public final Instant start,end;public final int days;
  Result(Metric m,String s,boolean c,List<SamsungDirectSamples.Row> r,Instant a,Instant b,int d){metric=m;state=s;complete=c;rows=r;start=a;end=b;days=d;}
  @Override public String toString(){return "SamsungDirectResult["+state+", count="+rows.size()+"]";}
 }
 public static Cancellation read(Activity activity,HealthDataStore store,Metric metric,String exactOrigin,int days,Instant trustedServerEnd,boolean sourcePurposeApproved,Completion completion){
  if(Looper.myLooper()!=Looper.getMainLooper())throw new IllegalStateException("main_thread_required");
  Objects.requireNonNull(activity);Objects.requireNonNull(store);Objects.requireNonNull(metric);Objects.requireNonNull(completion);Objects.requireNonNull(trustedServerEnd);
  if(!Set.of(7,30).contains(days)||exactOrigin==null||exactOrigin.length()>240||!exactOrigin.matches("[A-Za-z0-9_]+(?:\\.[A-Za-z0-9_]+)+"))throw new IllegalArgumentException("bounded_origin_window_required");
  Reader r=new Reader(activity,store,metric,exactOrigin,days,trustedServerEnd,completion);
  if(!sourcePurposeApproved){r.finish("source_purpose_required",false);return ()->{};}
  r.handler.postDelayed(r.deadline,40000);r.permissions(null);return ()->r.handler.post(()->r.finish("cancelled",false));
 }
 private static final class Reader {
  final Activity a;final HealthDataStore store;final Metric metric;final String origin;final int days;final Instant start,end;final Completion completion;final Handler handler=new Handler(Looper.getMainLooper());final SamsungReadControl control=new SamsungReadControl(System.nanoTime());final List<SamsungDirectSamples.Row> rows=new ArrayList<>();final List<AsyncSingleFuture<?>> futures=new ArrayList<>();final Runnable deadline=()->finish("deadline_incomplete",false);
  Reader(Activity a,HealthDataStore s,Metric m,String o,int d,Instant e,Completion c){this.a=a;store=s;metric=m;origin=o;days=d;end=e;start=e.minus(Duration.ofDays(d));completion=c;}
  Permission permission(){return Permission.of(metric==Metric.BLOOD_PRESSURE?DataTypes.BLOOD_PRESSURE:DataTypes.BLOOD_OXYGEN,AccessType.READ);}
  boolean foreground(){return !a.isFinishing()&&!a.isDestroyed()&&a.hasWindowFocus();}
  void finish(String state,boolean complete){if(!control.finish())return;handler.removeCallbacks(deadline);for(AsyncSingleFuture<?> f:futures)f.cancel(true);List<SamsungDirectSamples.Row> result;try{result=SamsungDirectSamples.deduplicate(rows);}catch(IllegalArgumentException conflict){result=List.of();state="conflicting_revision";complete=false;}completion.finished(new Result(metric,state,complete,result,start,end,days));}
  void permissions(String token){
   if(control.done())return;if(!foreground()){finish("foreground_lost_incomplete",false);return;}
   try{Permission p=permission();AsyncSingleFuture<Set<Permission>> f=store.getGrantedPermissionsAsync(Set.of(p));futures.add(f);f.setCallback(a.getMainExecutor(),granted->{if(control.done())return;if(!granted.contains(p)){finish("permission_required",false);return;}page(token);},error->finish("provider_access_unavailable",false));}catch(Exception ignored){finish("provider_access_unavailable",false);}
  }
  void page(String token){
   if(control.done())return;if(!foreground()){finish("foreground_lost_incomplete",false);return;}try{control.page(token,System.nanoTime());}catch(SamsungReadControl.Limit bound){finish(bound.state,false);return;}
   try{
    ReadDataRequest.DualTimeBuilder<HealthDataPoint> b=metric==Metric.BLOOD_PRESSURE?DataTypes.BLOOD_PRESSURE.getReadDataRequestBuilder():DataTypes.BLOOD_OXYGEN.getReadDataRequestBuilder();
    b.setInstantTimeFilter(InstantTimeFilter.of(start,end,true,false)).setSourceFilter(ReadSourceFilter.fromApplicationId(origin)).setOrdering(Ordering.ASC).setPageSize(1000);if(token!=null)b.setPageToken(token);
    AsyncSingleFuture<DataResponse<HealthDataPoint>> f=store.readDataAsync(b.build());futures.add(f);f.setCallback(a.getMainExecutor(),response->{if(control.done())return;if(!foreground()){finish("foreground_lost_incomplete",false);return;}try{
     for(HealthDataPoint p:response.getDataList())append(p);
     String next=response.getPageToken();if(next==null||next.isEmpty()){finish("read_complete",true);return;}permissions(next);
    }catch(SamsungReadControl.Limit bound){finish(bound.state,false);}catch(Exception ignored){finish("source_record_rejected",false);}},error->finish("provider_read_unavailable",false));
   }catch(Exception ignored){finish("provider_read_unavailable",false);}
  }
  void append(HealthDataPoint p){
   if(p.getDataSource()==null||!origin.equals(p.getDataSource().getAppId()))throw new IllegalArgumentException("mixed_source");
   String device=p.getDataSource().getDeviceId(),uid=p.getUid();Instant update=p.getUpdateTime();
   if(metric==Metric.BLOOD_PRESSURE){Float systolic=p.getValue(DataType.BloodPressureType.SYSTOLIC),diastolic=p.getValue(DataType.BloodPressureType.DIASTOLIC);if(systolic==null||diastolic==null)throw new IllegalArgumentException("paired_bp_required");add(SamsungDirectSamples.bloodPressure(origin,device,uid,update,p.getStartTime(),systolic,diastolic,start,end));}
   else{List<OxygenSaturation> series=p.getValue(DataType.BloodOxygenType.SERIES_DATA);if(series!=null&&!series.isEmpty()){int i=0;for(OxygenSaturation sample:series){add(SamsungDirectSamples.oxygen(origin,device,uid+":"+(i++),update,sample.getStartTime(),sample.getEndTime(),sample.getOxygenSaturation(),start,end));}}else{Float value=p.getValue(DataType.BloodOxygenType.OXYGEN_SATURATION);if(value==null)throw new IllegalArgumentException("oxygen_value_missing");add(SamsungDirectSamples.oxygen(origin,device,uid,update,p.getStartTime(),p.getEndTime(),value,start,end));}}
  }
  void add(SamsungDirectSamples.Row row){control.row();rows.add(row);}
 }
}
