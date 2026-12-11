package io.github.mrionator.animetracker;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.TextView;

/**
 * The Android app is a shell around the web app served by your Anime Tracker server,
 * so every feature added to the website shows up here without a new APK.
 */
public class MainActivity extends Activity {
    private static final String PREF_URL = "serverUrl";

    private FrameLayout root;
    private WebView web;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        root = new FrameLayout(this);
        // Android 15+ draws apps behind the system bars; pad so nothing is hidden.
        if (Build.VERSION.SDK_INT >= 35) {
            root.setOnApplyWindowInsetsListener((view, insets) -> {
                Insets i = insets.getInsets(WindowInsets.Type.systemBars()
                        | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                view.setPadding(i.left, i.top, i.right, i.bottom);
                return WindowInsets.CONSUMED;
            });
        }
        setContentView(root);

        String url = serverUrl();
        if (url.isEmpty()) showSetup(null);
        else showWeb(url);
    }

    private String serverUrl() {
        if (!BuildConfig.SERVER_URL.isEmpty()) return BuildConfig.SERVER_URL;
        return getPreferences(MODE_PRIVATE).getString(PREF_URL, "");
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void showWeb(String url) {
        web = new WebView(this);
        web.setBackgroundColor(getColor(R.color.background));
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        // Without a WebChromeClient, confirm() dialogs silently return false.
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri target = request.getUrl();
                if (staysInApp(target)) return false;
                openExternally(target);
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame() && view == web) {
                    showSetup(getString(R.string.connect_failed, error.getDescription()));
                }
            }
        });
        root.removeAllViews();
        root.addView(web);
        web.loadUrl(url);
    }

    /** Our own server, plus the sign-in pages that must return to it with the same session. */
    private boolean staysInApp(Uri target) {
        String scheme = target.getScheme();
        String host = target.getHost();
        if (host == null || !("http".equals(scheme) || "https".equals(scheme))) return false;
        if (host.equalsIgnoreCase(Uri.parse(serverUrl()).getHost())) return true;
        return "https".equals(scheme) && (host.equals("anilist.co") || host.equals("myanimelist.net"));
    }

    private void openExternally(Uri target) {
        String scheme = target.getScheme();
        if (!("http".equals(scheme) || "https".equals(scheme) || "mailto".equals(scheme))) return;
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, target));
        } catch (ActivityNotFoundException ignored) {
            // No app can open it; stay where we are.
        }
    }

    /** Asks for the server address on first launch, or when the server can't be reached. */
    private void showSetup(String error) {
        WebView old = web;
        web = null;
        root.removeAllViews();
        // Destroy after the current WebView callback has returned.
        if (old != null) root.post(old::destroy);
        getLayoutInflater().inflate(R.layout.setup, root, true);

        TextView message = findViewById(R.id.error);
        EditText address = findViewById(R.id.address);
        Button connect = findViewById(R.id.connect);

        if (error != null) {
            message.setText(error);
            message.setVisibility(View.VISIBLE);
        }
        if (!BuildConfig.SERVER_URL.isEmpty()) {
            findViewById(R.id.help).setVisibility(View.GONE);
            address.setVisibility(View.GONE);
            connect.setText(R.string.retry);
            connect.setOnClickListener(v -> showWeb(BuildConfig.SERVER_URL));
            return;
        }
        address.setText(serverUrl());
        connect.setOnClickListener(v -> {
            String url = normalize(address.getText().toString());
            if (url == null) {
                message.setText(R.string.bad_address);
                message.setVisibility(View.VISIBLE);
                return;
            }
            getPreferences(MODE_PRIVATE).edit().putString(PREF_URL, url).apply();
            showWeb(url);
        });
    }

    /** "192.168.1.5:8000" becomes http (home network); "example.com" becomes https. */
    private static String normalize(String input) {
        String url = input.trim().replaceAll("/+$", "");
        if (url.isEmpty() || url.contains(" ")) return null;
        if (!url.contains("://")) {
            boolean isIp = url.matches("\\d{1,3}(\\.\\d{1,3}){3}(:\\d+)?(/.*)?");
            url = (isIp ? "http://" : "https://") + url;
        }
        Uri parsed = Uri.parse(url);
        boolean web = "http".equals(parsed.getScheme()) || "https".equals(parsed.getScheme());
        return web && parsed.getHost() != null && !parsed.getHost().isEmpty() ? url : null;
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        if (web != null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    @Override
    protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush(); // keep the user signed in
    }

    @Override
    protected void onDestroy() {
        if (web != null) {
            root.removeView(web);
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
