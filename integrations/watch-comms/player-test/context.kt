package android.content
import java.io.File
open class Context(val cacheDir:File,val manager:android.media.AudioManager){fun<T> getSystemService(c:Class<T>):T=c.cast(manager)}
