package android.os
class Looper {companion object{private val main=Looper();fun getMainLooper()=main;fun myLooper()=main}}
class Handler {val tasks=mutableListOf<Runnable>();fun postDelayed(r:Runnable,n:Long){tasks.add(r)};fun removeCallbacks(r:Runnable){tasks.remove(r)}}
