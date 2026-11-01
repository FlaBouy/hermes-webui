package biggy.comms.android
object BiggyTransport{fun sha(b:ByteArray)=java.security.MessageDigest.getInstance("SHA-256").digest(b).joinToString(""){"%02x".format(it)}}
