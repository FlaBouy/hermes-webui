package local.biggy.health;
import java.time.Instant;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
/** Pure typed source normalization. No inference, OCR, network, logs or identifier display. */
public final class SamsungDirectSamples {
 private SamsungDirectSamples(){}
 public static final class Row {
  public final String metric,origin,privateRecordKey,privateDeviceId,unit;public final Instant start,end;public final long revision;public final double first,second;
  private Row(String m,String o,String k,String device,String u,Instant s,Instant e,long r,double a,double b){metric=m;origin=o;privateRecordKey=k;privateDeviceId=device;unit=u;start=s;end=e;revision=r;first=a;second=b;}
  @Override public String toString(){return "SamsungDirectSample[private]";}
 }
 public static Row bloodPressure(String origin,String device,String uid,Instant updated,Instant measured,double systolic,double diastolic,Instant from,Instant to){
  return make("blood_pressure",origin,device,uid,updated,measured,measured,systolic,diastolic,from,to);
 }
 public static Row oxygen(String origin,String device,String uid,Instant updated,Instant start,Instant end,double percent,Instant from,Instant to){return make("oxygen_saturation",origin,device,uid,updated,start,end,percent,Double.NaN,from,to);}
 private static Row make(String metric,String origin,String device,String uid,Instant updated,Instant start,Instant end,double first,double second,Instant from,Instant to){
  if(origin==null||origin.length()>240||!origin.matches("[A-Za-z0-9_]+(?:\\.[A-Za-z0-9_]+)+")||device==null||device.isBlank()||device.length()>512||uid==null||uid.isBlank()||uid.length()>512||updated==null||start==null||end==null||from==null||to==null||!from.isBefore(to)||start.isBefore(from)||!start.isBefore(to)||end.isBefore(start)||end.isAfter(to)||updated.toEpochMilli()<0||!Double.isFinite(first))throw new IllegalArgumentException("source_record_rejected");
  if(metric.equals("blood_pressure")?first<1||first>500||!Double.isFinite(second)||second<1||second>500:first<0||first>100)throw new IllegalArgumentException("source_value_rejected");
  try {String seed=origin+"\u0000"+device+"\u0000"+uid;byte[] digest=MessageDigest.getInstance("SHA-256").digest(seed.getBytes(StandardCharsets.UTF_8));StringBuilder hex=new StringBuilder();for(byte value:digest)hex.append(String.format(java.util.Locale.ROOT,"%02x",value&255));String key=hex.toString();return new Row(metric,origin,key,device,metric.equals("blood_pressure")?"mmHg":"%",start,end,updated.toEpochMilli(),first,second);}catch(java.security.NoSuchAlgorithmException impossible){throw new IllegalStateException("digest_unavailable");}
 }
 public static List<Row> deduplicate(List<Row> input){
  if(input.size()>5000)throw new IllegalArgumentException("sample_bound");Map<String,Row> selected=new LinkedHashMap<>();
  for(Row r:input){String k=r.privateRecordKey+":"+r.start+":"+r.end;Row old=selected.get(k);if(old==null||old.revision<r.revision)selected.put(k,r);else if(old.revision==r.revision&&(old.first!=r.first||Double.doubleToLongBits(old.second)!=Double.doubleToLongBits(r.second)))throw new IllegalArgumentException("conflicting_revision");}
  List<Row> out=new ArrayList<>(selected.values());out.sort(Comparator.comparing(r->r.start));return List.copyOf(out);
 }
}
