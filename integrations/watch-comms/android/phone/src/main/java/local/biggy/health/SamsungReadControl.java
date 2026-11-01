package local.biggy.health;
import java.util.*;import java.util.concurrent.atomic.AtomicBoolean;
/** Pure bounds/cancellation state used by the actual SDK adapter. */
public final class SamsungReadControl {
 public static final int MAX_PAGES=4,MAX_ROWS=2000;private final long started;private int pages,rows;private final Set<String>tokens=new HashSet<>();private final AtomicBoolean done=new AtomicBoolean();
 public SamsungReadControl(long startNanos){started=startNanos;}
 public boolean done(){return done.get();}public boolean finish(){return done.compareAndSet(false,true);}
 public void page(String token,long now){if(done())throw new Limit("cancelled");if(now-started>=40000000000L)throw new Limit("deadline_incomplete");if(pages>=MAX_PAGES)throw new Limit("page_bound_incomplete");if(token!=null&&(token.isEmpty()||token.length()>2048||!tokens.add(token)))throw new Limit("pagination_token_rejected");pages++;}
 public void row(){if(done())throw new Limit("cancelled");if(rows>=MAX_ROWS)throw new Limit("sample_bound_incomplete");rows++;}
 public static final class Limit extends RuntimeException {private static final long serialVersionUID=1L;public final String state;Limit(String state){super(state);this.state=state;}}
}
