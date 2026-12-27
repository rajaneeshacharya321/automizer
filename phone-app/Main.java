package com.rajaneesh.automizer;
import android.app.*; import android.os.*; import android.webkit.*; import android.widget.EditText;
import android.content.SharedPreferences; import android.content.Intent; import android.content.pm.PackageInstaller; import android.net.http.*; import java.security.MessageDigest;

public class Main extends Activity {
    WebView web; SharedPreferences p;
    public void onCreate(Bundle b) {
        super.onCreate(b);
        p = getPreferences(0); web = new WebView(this); setContentView(web);
        web.getSettings().setJavaScriptEnabled(true); web.getSettings().setDomStorageEnabled(true);
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            // The PC uses its own certificate: remember it the first time, refuse any other.
            public void onReceivedSslError(WebView v, SslErrorHandler h, SslError e) {
                try {
                    byte[] c = SslCertificate.saveState(e.getCertificate()).getByteArray("x509-certificate");
                    String f = java.util.Arrays.toString(MessageDigest.getInstance("SHA-256").digest(c));
                    if (!p.contains("pin")) p.edit().putString("pin", f).apply();
                    if (f.equals(p.getString("pin", ""))) h.proceed(); else { h.cancel(); ask(); }
                } catch (Exception x) { h.cancel(); }
            }
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) { if (r.isForMainFrame()) ask(); }
        });
        if (p.contains("host")) web.loadUrl("https://" + p.getString("host", "") + "/"); else ask();
    }
    // Releases are tagged phone-<versionCode>. A newer one is offered as a browser download.
    void checkUpdate() {
        try (java.io.InputStream in = new java.net.URL("https://api.github.com/repos/rajaneeshacharya321/automizer/releases/latest").openStream()) {
            org.json.JSONObject r = new org.json.JSONObject(new java.util.Scanner(in, "UTF-8").useDelimiter("\\A").next());
            int newest = Integer.parseInt(r.getString("tag_name").replace("phone-", ""));
            if (newest <= getPackageManager().getPackageInfo(getPackageName(), 0).versionCode || newest <= tried) return;
            tried = newest; // one attempt per run, so a cancelled install does not ask again and again
            install(r.getJSONArray("assets").getJSONObject(0).getString("browser_download_url"));
        } catch (Exception ignored) { }
    }
    int tried;
    // Android asks to confirm the first in-app update; on Android 12+ later ones can install by themselves.
    void install(String url) throws Exception {
        PackageInstaller pi = getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams sp = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        sp.setAppPackageName(getPackageName());
        if (Build.VERSION.SDK_INT >= 31) sp.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED);
        try (PackageInstaller.Session s = pi.openSession(pi.createSession(sp))) {
            try (java.io.InputStream in = new java.net.URL(url).openStream(); java.io.OutputStream out = s.openWrite("app", 0, -1)) {
                byte[] buf = new byte[65536];
                for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
                s.fsync(out);
            }
            int flags = Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0;
            s.commit(PendingIntent.getActivity(this, 0, new Intent(this, Main.class), flags).getIntentSender());
        }
    }
    protected void onResume() { super.onResume(); new Thread(this::checkUpdate).start(); }
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        if (i.getIntExtra(PackageInstaller.EXTRA_STATUS, 0) == PackageInstaller.STATUS_PENDING_USER_ACTION)
            startActivity((Intent) i.getParcelableExtra(Intent.EXTRA_INTENT));
    }
    void ask() {
        final EditText t = new EditText(this); t.setText(p.getString("host", "")); t.setHint("192.168.1.5:8790");
        new AlertDialog.Builder(this).setTitle("PC address").setView(t).setPositiveButton("Connect", (d, w) -> {
            String h = t.getText().toString().trim();
            p.edit().putString("host", h).remove("pin").apply();
            web.loadUrl("https://" + h + "/");
        }).show();
    }
}
