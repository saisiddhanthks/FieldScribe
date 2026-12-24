package in.fieldscribe.app;

import android.Manifest;
import android.app.Activity;
import android.content.ContentValues;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Bundle;
import android.util.Base64;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.HashMap;
import java.util.Map;

/**
 * FieldScribe for Android. The whole app (screens, Python backend, speech model) is inside the package under assets/www and is shown
 * in a WebView from a private https address, which the microphone and the app's storage need. Nothing is fetched from a server.
 */
public class MainActivity extends Activity {
    private static final String HOST = "appassets.androidplatform.net";      // reserved by Google for files inside an app
    private static final int ASK_MIC = 1;
    private WebView web;
    private PermissionRequest waiting;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        web = new WebView(this);
        web.setBackgroundColor(0xFF000000);
        setContentView(web);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        web.setWebViewClient(new Pages());
        web.setWebChromeClient(new Chrome());
        web.addJavascriptInterface(new Native(), "FSNative");
        web.loadUrl("https://" + HOST + "/index.html");
    }

    private final class Pages extends WebViewClient {
        @Override
        public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
            Uri u = request.getUrl();
            if (!HOST.equals(u.getHost())) return null;
            String path = u.getPath();
            if (path == null || path.equals("/")) path = "/index.html";
            Map<String, String> h = new HashMap<String, String>();
            h.put("Cache-Control", "no-cache");
            if (!path.contains("..")) {
                try {
                    InputStream in = getAssets().open("www" + path);
                    return new WebResourceResponse(mime(path), text(path) ? "utf-8" : null, 200, "OK", h, in);
                } catch (IOException missing) {
                    // answered below
                }
            }
            return new WebResourceResponse("text/plain", "utf-8", 404, "Not Found", h, new java.io.ByteArrayInputStream(new byte[0]));
        }

        // Android 7+ calls this. It has no @Override because the compile-time Android library is older than that.
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            Uri u = request.getUrl();
            if (HOST.equals(u.getHost())) return false;
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, u));
            } catch (RuntimeException none) {
                Toast.makeText(MainActivity.this, "No app can open this link", Toast.LENGTH_SHORT).show();
            }
            return true;
        }
    }

    private static boolean text(String p) {
        return p.endsWith(".html") || p.endsWith(".js") || p.endsWith(".mjs") || p.endsWith(".css") || p.endsWith(".json") || p.endsWith(".svg")
                || p.endsWith(".txt") || p.endsWith(".webmanifest");
    }

    private static String mime(String p) {
        if (p.endsWith(".html")) return "text/html";
        if (p.endsWith(".js") || p.endsWith(".mjs")) return "text/javascript";
        if (p.endsWith(".css")) return "text/css";
        if (p.endsWith(".json")) return "application/json";
        if (p.endsWith(".webmanifest")) return "application/manifest+json";
        if (p.endsWith(".wasm")) return "application/wasm";
        if (p.endsWith(".svg")) return "image/svg+xml";
        if (p.endsWith(".png")) return "image/png";
        if (p.endsWith(".woff2")) return "font/woff2";
        if (p.endsWith(".woff")) return "font/woff";
        if (p.endsWith(".txt")) return "text/plain";
        return "application/octet-stream";
    }

    private final class Chrome extends WebChromeClient {
        @Override
        public void onPermissionRequest(final PermissionRequest request) {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    boolean ours = HOST.equals(request.getOrigin().getHost());
                    boolean mic = false;
                    for (String r : request.getResources()) mic |= PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r);
                    if (!ours || !mic) {
                        request.deny();
                    } else if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                        request.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
                    } else {
                        if (waiting != null) waiting.deny();
                        waiting = request;
                        requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, ASK_MIC);
                    }
                }
            });
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] names, int[] results) {
        if (code != ASK_MIC || waiting == null) return;
        PermissionRequest r = waiting;
        waiting = null;
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) r.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
        else r.deny();
    }

    /** Saves a PDF or export to Downloads and opens it. */
    private final class Native {
        @JavascriptInterface
        public void openFile(final String name, final String type, final String base64) {
            try {
                ContentValues v = new ContentValues();
                v.put("_display_name", name.replaceAll("[^A-Za-z0-9._ -]", "_"));
                v.put("mime_type", type);
                v.put("relative_path", "Download/FieldScribe");
                final Uri uri = getContentResolver().insert(Uri.parse("content://media/external/downloads"), v);
                if (uri == null) throw new IOException("no storage");
                OutputStream out = getContentResolver().openOutputStream(uri);
                if (out == null) throw new IOException("no storage");
                try {
                    out.write(Base64.decode(base64, Base64.DEFAULT));
                } finally {
                    out.close();
                }
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        Toast.makeText(MainActivity.this, "Saved in Downloads, FieldScribe folder", Toast.LENGTH_LONG).show();
                        Intent i = new Intent(Intent.ACTION_VIEW).setDataAndType(uri, type).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                        try {
                            startActivity(Intent.createChooser(i, name).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));
                        } catch (RuntimeException none) {
                            Toast.makeText(MainActivity.this, "Install a PDF viewer to open it", Toast.LENGTH_LONG).show();
                        }
                    }
                });
            } catch (final Exception e) {
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        Toast.makeText(MainActivity.this, "Could not save the file: " + e.getMessage(), Toast.LENGTH_LONG).show();
                    }
                });
            }
        }
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else moveTaskToBack(true);
    }

    @Override
    protected void onDestroy() {
        web.destroy();
        super.onDestroy();
    }
}
