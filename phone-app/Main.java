package com.rajaneesh.automizer;
import android.app.*; import android.os.*; import android.webkit.*; import android.widget.EditText;
import android.content.SharedPreferences; import android.net.http.*; import java.security.MessageDigest;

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
        new Thread(this::checkUpdate).start();
    }
    // Releases are tagged phone-<versionCode>. A newer one is offered as a browser download.
    void checkUpdate() {
        try (java.io.InputStream in = new java.net.URL("https://api.github.com/repos/rajaneeshacharya321/automizer/releases/latest").openStream()) {
            org.json.JSONObject r = new org.json.JSONObject(new java.util.Scanner(in, "UTF-8").useDelimiter("\\A").next());
            int newest = Integer.parseInt(r.getString("tag_name").replace("phone-", ""));
            if (newest <= getPackageManager().getPackageInfo(getPackageName(), 0).versionCode) return;
            String url = r.getJSONArray("assets").getJSONObject(0).getString("browser_download_url");
            runOnUiThread(() -> new AlertDialog.Builder(this).setTitle("Update available")
                .setPositiveButton("Download", (d, w) -> startActivity(new android.content.Intent("android.intent.action.VIEW", android.net.Uri.parse(url))))
                .setNegativeButton("Later", null).show());
        } catch (Exception ignored) { }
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
