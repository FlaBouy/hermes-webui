package biggy.comms

/** Serializes destruction with durable callback updates. An old service cannot
 * overwrite the new service's journal after Android recreates it. */
class Lifetime {
    private var open=true
    @Synchronized fun apply(action:()->Unit):Boolean {
        if(!open)return false
        action();return true
    }
    @Synchronized fun close(){open=false}
}
