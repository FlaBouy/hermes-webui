package biggy.comms

/** Retransmit an already-made approval only for the exact same unexpired offer.
 * Neither Bluetooth contact nor duplicate delivery authorizes a different offer. */
fun reuseWatchApproval(approvedTransaction: String?, approved: Binding?,
    offeredTransaction: String, offered: Binding, now: Long): Boolean =
    approvedTransaction != null && approvedTransaction == offeredTransaction &&
        approved == offered && offered.expires > now
