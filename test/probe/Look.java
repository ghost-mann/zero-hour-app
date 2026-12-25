package probe;
import android.accessibilityservice.AccessibilityServiceInfo;
import android.app.*;
import android.graphics.Rect;
import android.os.*;
import android.util.Base64;
import android.view.accessibility.AccessibilityNodeInfo;
import org.json.*;

/** Reads what is on screen right now. `uiautomator dump` waits for the screen to stop changing, which a running timer never does. */
public class Look extends Instrumentation {
  @Override public void onCreate(Bundle b) { super.onCreate(b); start(); }
  @Override public void onStart() {
    JSONArray out = new JSONArray();
    try {
      UiAutomation u = getUiAutomation(); AccessibilityServiceInfo i = u.getServiceInfo();
      i.flags |= AccessibilityServiceInfo.FLAG_INCLUDE_NOT_IMPORTANT_VIEWS | AccessibilityServiceInfo.FLAG_REPORT_VIEW_IDS; u.setServiceInfo(i);
      AccessibilityNodeInfo r = null;
      for (int n = 0; n < 20 && (r = u.getRootInActiveWindow()) == null; n++) SystemClock.sleep(100);
      if (r != null) walk(r, out);
    } catch (Exception e) { }
    Bundle b = new Bundle(); b.putString("tree", Base64.encodeToString(out.toString().getBytes(), Base64.NO_WRAP)); finish(0, b);
  }
  static void walk(AccessibilityNodeInfo n, JSONArray out) throws JSONException {
    if (!n.isVisibleToUser()) return;
    Rect r = new Rect(); n.getBoundsInScreen(r);
    out.put(new JSONArray().put(s(n.getText())).put(s(n.getContentDescription())).put(s(n.getViewIdResourceName())).put(r.left).put(r.top).put(r.right).put(r.bottom));
    for (int i = 0; i < n.getChildCount(); i++) { AccessibilityNodeInfo c = n.getChild(i); if (c != null) walk(c, out); }
  }
  static String s(CharSequence c) { return c == null ? "" : c.toString(); }
}
