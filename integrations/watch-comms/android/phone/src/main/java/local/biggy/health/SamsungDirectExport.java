package local.biggy.health;
import org.json.*;
/** DTO only. Existing authenticated client owns delivery; no automatic upload. */
public final class SamsungDirectExport {
 private SamsungDirectExport(){}
 public static JSONObject snapshot(String origin,SamsungDirectReader.Result result)throws JSONException{
  if(!java.util.Set.of("read_complete","deadline_incomplete","page_bound_incomplete","sample_bound_incomplete").contains(result.state))throw new IllegalArgumentException("reader_result_not_admissible");
  JSONArray rows=new JSONArray();String metric=result.metric==SamsungDirectReader.Metric.BLOOD_PRESSURE?"blood_pressure":"oxygen_saturation";
  for(SamsungDirectSamples.Row r:result.rows){if(!origin.equals(r.origin)||(metric!=null&&!metric.equals(r.metric)))throw new IllegalArgumentException("mixed_source");metric=r.metric;JSONObject value=r.metric.equals("blood_pressure")?new JSONObject().put("systolic",r.first).put("diastolic",r.second):null;rows.put(new JSONObject().put("transport","samsung_health_data").put("origin_package",origin).put("metric",r.metric).put("provider_record_id",r.privateRecordKey).put("provider_device_id",r.privateDeviceId).put("revision",r.revision).put("measured_at",r.start.toString()).put("measurement_end_at",r.end.toString()).put("unit",r.unit).put("value",value==null?r.first:value));}
  JSONObject packet=new JSONObject().put("schema","biggy.phone-health-export.v1").put("transport","samsung_health_data").put("origin_package",origin).put("metric",metric).put("window_days",result.days).put("start",result.start.toString()).put("end",result.end.toString()).put("complete",result.complete).put("state",result.state).put("rows",rows);
  if(packet.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8).length>2*1024*1024)throw new IllegalArgumentException("transport_body_bound");return packet;
 }
}
