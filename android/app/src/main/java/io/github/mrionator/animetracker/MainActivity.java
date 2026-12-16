package io.github.mrionator.animetracker;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.util.Base64;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;

/**
 * The Android app is a shell around the web app served by your Anime Tracker server,
 * so every feature added to the website shows up here without a new APK.
 */
public class MainActivity extends Activity {
    private static final String PREF_VERIFIER = "signInVerifier";
    /** The web app sends the user here to sign in with Google, AniList or MyAnimeList. */
    private static final String SIGN_IN_PATH = "/api/auth/oauth/";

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

        if (!finishSignIn(getIntent())) showWeb(BuildConfig.SERVER_URL);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        finishSignIn(intent);
    }

    /**
     * Google refuses to sign people in inside an embedded web view, so sign-in happens in the phone's
     * browser. The verifier stays here; only an app that holds it can redeem the result.
     */
    private void startSignIn(Uri start) {
        byte[] random = new byte[32];
        new SecureRandom().nextBytes(random);
        String verifier = Base64.encodeToString(random, Base64.URL_SAFE | Base64.NO_PADDING | Base64.NO_WRAP);
        getPreferences(MODE_PRIVATE).edit().putString(PREF_VERIFIER, verifier).apply();
        openExternally(start.buildUpon().appendQueryParameter("app_challenge", sha256(verifier)).build());
    }

    /** Handles the link the browser uses to return here. */
    private boolean finishSignIn(Intent intent) {
        Uri data = intent.getData();
        if (data == null || !BuildConfig.APPLICATION_ID.equals(data.getScheme()) || !"auth".equals(data.getHost())) {
            return false;
        }
        intent.setData(null); // use it once
        String ticket = data.getQueryParameter("ticket");
        Uri.Builder next = Uri.parse(BuildConfig.SERVER_URL).buildUpon();
        if (ticket != null) {
            next.appendEncodedPath("api/auth/app-login")
                    .appendQueryParameter("ticket", ticket)
                    .appendQueryParameter("verifier", getPreferences(MODE_PRIVATE).getString(PREF_VERIFIER, ""));
        } else {
            next.appendEncodedPath("login").appendQueryParameter("error", data.getQueryParameter("error"));
        }
        showWeb(next.build().toString());
        return true;
    }

    private static String sha256(String value) {
        try {
            StringBuilder hex = new StringBuilder();
            for (byte b : MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8))) {
                hex.append(String.format("%02x", b));
            }
            return hex.toString();
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e); // every Android device has SHA-256
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void showWeb(String url) {
        if (web != null) {
            web.loadUrl(url);
            return;
        }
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
                String path = target.getPath();
                if (staysInApp(target)) {
                    if (path == null || !path.startsWith(SIGN_IN_PATH)) return false;
                    startSignIn(target);
                    return true;
                }
                openExternally(target);
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame() && view == web) {
                    showOffline();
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
        if (host.equalsIgnoreCase(Uri.parse(BuildConfig.SERVER_URL).getHost())) return true;
        return "https".equals(scheme) && (host.equals("anilist.co") || host.equals("myanimelist.net"));
    }

    private void openExternally(Uri target) {
        String scheme = target.getScheme();
        // stremio: installs the Anime Tracker addon in the Stremio app.
        if (!("http".equals(scheme) || "https".equals(scheme) || "mailto".equals(scheme) || "stremio".equals(scheme))) {
            return;
        }
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, target));
        } catch (ActivityNotFoundException ignored) {
            // No app can open it; stay where we are.
        }
    }

    /** Shown when the server can't be reached. */
    private void showOffline() {
        WebView old = web;
        web = null;
        root.removeAllViews();
        // Destroy after the current WebView callback has returned.
        if (old != null) root.post(old::destroy);
        getLayoutInflater().inflate(R.layout.offline, root, true);
        findViewById(R.id.retry).setOnClickListener(v -> showWeb(BuildConfig.SERVER_URL));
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
