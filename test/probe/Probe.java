package probe;
import android.app.Activity;
import android.os.Bundle;
import android.util.Log;
import java.io.*;
import java.net.*;

/** Tries to get data out in several ways and logs what worked, so the test knows what the phone really let through. */
public class Probe extends Activity {
  interface Try { void run() throws Exception; }
  static String go(Try t) { try { t.run(); return "ok"; } catch (Throwable e) { return "no"; } }

  @Override protected void onCreate(Bundle b) {
    super.onCreate(b);
    String id = getIntent().getStringExtra("id"), tag = getPackageName();
    int port = getIntent().getIntExtra("port", 0);
    if (id == null) return;
    boolean stream = getIntent().getBooleanExtra("stream", false);
    if (stream) new Thread(() -> {
      try (Socket s = new Socket()) {
        s.connect(new InetSocketAddress("10.0.2.2", port), 4000);
        s.getOutputStream().write("GET /stream HTTP/1.0\r\n\r\n".getBytes());
        BufferedReader r = new BufferedReader(new InputStreamReader(s.getInputStream()));
        for (String l; (l = r.readLine()) != null; ) if (l.startsWith("line")) Log.i("ZHPROBE", tag + " " + id + " " + l);
      } catch (Exception e) { }
      Log.i("ZHPROBE", tag + " " + id + " stream over");
    }).start();
    else new Thread(() -> {
      String[] r = { "no", "no", "no" }; // "no" also when still waiting at the end
      Thread[] all = {
        new Thread(() -> r[0] = go(() -> { try (Socket s = new Socket()) {
          s.connect(new InetSocketAddress("10.0.2.2", port), 4000); s.setSoTimeout(4000);
          s.getOutputStream().write("GET / HTTP/1.0\r\n\r\n".getBytes());
          if (s.getInputStream().read() < 0) throw new IOException(); } })),
        new Thread(() -> r[1] = go(() -> { try (DatagramSocket s = new DatagramSocket()) {
          s.setSoTimeout(1500); byte[] x = id.getBytes();
          for (int i = 0; ; i++) try {
            s.send(new DatagramPacket(x, x.length, InetAddress.getByName("10.0.2.2"), port)); s.receive(new DatagramPacket(new byte[64], 64)); break;
          } catch (IOException e) { if (i == 2) throw e; } } })),
        new Thread(() -> r[2] = go(() -> InetAddress.getByName("example.com"))) };
      try { for (Thread t : all) t.start(); for (Thread t : all) t.join(9000); } catch (InterruptedException e) { }
      Log.i("ZHPROBE", tag + " " + id + " tcp=" + r[0] + " udp=" + r[1] + " dns=" + r[2] + " end");
    }).start();
  }
}
