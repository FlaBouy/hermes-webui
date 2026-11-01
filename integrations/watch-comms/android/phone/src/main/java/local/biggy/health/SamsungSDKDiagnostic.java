package local.biggy.health;
import com.samsung.android.sdk.health.data.error.*;
/** Finite diagnostic metadata only. Never messages, stacks, causes or record data. */
public final class SamsungSDKDiagnostic {
 private SamsungSDKDiagnostic(){}
 public enum Phase { STORE_CREATE, PERMISSION_QUERY_SETUP, PERMISSION_QUERY_CALLBACK }
 public static String state(Phase phase,Throwable error){
  final String category;
  if(error instanceof AuthorizationException)category="AUTHORIZATION";
  else if(error instanceof ResolvablePlatformException)category="RESOLVABLE_PLATFORM";
  else if(error instanceof InvalidRequestException)category="INVALID_REQUEST";
  else if(error instanceof PlatformInternalException)category="PLATFORM_INTERNAL";
  else if(error instanceof HealthDataException)category="HEALTH_DATA_OTHER";
  else if(error instanceof SecurityException)category="SECURITY";
  else if(error instanceof IllegalStateException)category="ILLEGAL_STATE";
  else if(error instanceof LinkageError)category="LINKAGE";
  else category="OTHER";
  Integer code=error instanceof HealthDataException?((HealthDataException)error).getErrorCode():null;
  return "sdk_access_unavailable["+phase.name()+"/"+category+"/code="+(code==null?"none":code.toString())+"]";
 }
}
