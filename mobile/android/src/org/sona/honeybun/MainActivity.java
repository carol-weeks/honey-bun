// Honey Bun for Android: the phone version of Honey Bun, from the server, in an app of its own. The first
// time it asks for the address of the server. Files are chosen with Android's own file picker, and saved by
// Android's own downloads.
// Copyright (C) 2026 Carol and Josh (jhdrummer3). GNU AGPL v3 or later.
package org.sona.honeybun;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.text.InputType;
import android.util.TypedValue;
import android.view.View;
import android.view.WindowInsets;
import android.view.inputmethod.EditorInfo;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.util.HashMap;
import java.util.Map;

public final class MainActivity extends Activity {
    private static final int PICK_FILE = 1;
    private SharedPreferences prefs;
    private WebView web;
    private ValueCallback<Uri[]> pending;
    private final Map<Long, String> saving = new HashMap<>();
    private final BroadcastReceiver saved = new BroadcastReceiver() {
        @Override public void onReceive(Context c, Intent i) { tellSaved(i.getLongExtra(DownloadManager.EXTRA_DOWNLOAD_ID, -1)); }
    };

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        prefs = getSharedPreferences("honey-bun", MODE_PRIVATE);
        IntentFilter f = new IntentFilter(DownloadManager.ACTION_DOWNLOAD_COMPLETE);
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(saved, f, Context.RECEIVER_EXPORTED); else registerReceiver(saved, f);
        String server = prefs.getString("server", "");
        if (server.isEmpty()) showSetup(""); else showWeb(server);
    }

    private int dp(int v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics());
    }

    /** Keeps clear of the camera, the bars and the keyboard. */
    private void keepClear(View v, int more) {
        v.setOnApplyWindowInsetsListener((x, in) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets i = in.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                x.setPadding(i.left + more, i.top + more, i.right + more, i.bottom + more);
                return WindowInsets.CONSUMED;
            }
            x.setPadding(in.getSystemWindowInsetLeft() + more, in.getSystemWindowInsetTop() + more,
                    in.getSystemWindowInsetRight() + more, in.getSystemWindowInsetBottom() + more);
            return in.consumeSystemWindowInsets();
        });
    }

    private TextView text(LinearLayout box, String s, int sp, boolean heading) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        t.setPadding(0, dp(8), 0, dp(8));
        if (heading) t.setTypeface(Typeface.DEFAULT_BOLD);
        if (heading) t.setAccessibilityHeading(true);
        box.addView(t);
        return t;
    }

    /** The address, tidied, or null. http is only for a server in the same home, as in the computer version. */
    static String tidy(String s) {
        s = s.trim().replaceAll("/+$", "").replaceAll("/app$", "");
        if (!s.matches("(?i)^https?://.*")) s = (home(Uri.parse("http://" + s).getHost()) ? "http://" : "https://") + s;
        Uri u = Uri.parse(s);
        if (u.getHost() == null || !u.getHost().matches("[A-Za-z0-9.:\\[\\]-]+") || u.getUserInfo() != null) return null;
        return "https".equalsIgnoreCase(u.getScheme()) || home(u.getHost()) ? s : null;
    }

    static boolean home(String h) {
        return h != null && (h.equals("localhost") || h.endsWith(".local") || h.matches("10(\\.\\d{1,3}){3}|127(\\.\\d{1,3}){3}|"
                + "192\\.168(\\.\\d{1,3}){2}|172\\.(1[6-9]|2\\d|3[01])(\\.\\d{1,3}){2}"));
    }

    /** The screen for the address of the server. message: a problem, or "". */
    private void showSetup(String message) {
        if (web != null) { web.destroy(); web = null; }
        ScrollView sv = new ScrollView(this);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        sv.addView(box);
        text(box, "Honey Bun", 26, true);
        TextView problem = text(box, message, 18, false);
        problem.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_ASSERTIVE);
        problem.setVisibility(message.isEmpty() ? View.GONE : View.VISIBLE);
        text(box, "Shared folders for Sona people. Type the address of your Honey Bun server. The person who invited you has it.", 18, false);
        TextView label = text(box, "Address of the server", 18, false);
        EditText addr = new EditText(this);
        addr.setSingleLine(true);
        addr.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        addr.setImeOptions(EditorInfo.IME_ACTION_GO);
        addr.setTextSize(TypedValue.COMPLEX_UNIT_SP, 18);
        addr.setText(prefs.getString("server", ""));
        addr.setId(View.generateViewId());
        label.setLabelFor(addr.getId());
        box.addView(addr);
        Runnable go = () -> {
            String s = tidy(addr.getText().toString());
            if (s == null) {
                problem.setText("That address is not right. On the internet it has to start with https.");
                problem.setVisibility(View.VISIBLE);
                return;
            }
            prefs.edit().putString("server", s).apply();
            showWeb(s);
        };
        addr.setOnEditorActionListener((v, act, e) -> { if (act == EditorInfo.IME_ACTION_GO) { go.run(); return true; } return false; });
        Button b = new Button(this);
        b.setText("Connect");
        b.setAllCaps(false);
        b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 18);
        b.setMinHeight(dp(56));
        b.setOnClickListener(v -> go.run());
        box.addView(b, new LinearLayout.LayoutParams(-1, -2));
        keepClear(sv, dp(16));
        setContentView(sv);
    }

    private void showWeb(String server) {
        final Uri home = Uri.parse(server + "/app/");
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                Uri u = r.getUrl();
                if (home.getScheme().equals(u.getScheme()) && home.getAuthority().equals(u.getAuthority())) return false;
                if (!r.hasGesture()) return true;
                String how = u.getScheme();
                if (!"https".equals(how) && !"http".equals(how) && !"mailto".equals(how)) return true;
                try { startActivity(new Intent("mailto".equals(how) ? Intent.ACTION_SENDTO : Intent.ACTION_VIEW, u)); }
                catch (ActivityNotFoundException e) { Toast.makeText(MainActivity.this, "There is no app on this phone to open that.", Toast.LENGTH_LONG).show(); }
                return true;
            }
            @Override public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame()) v.post(() -> { if (v == web) showSetup("The Honey Bun server did not answer. Check the address and your internet connection, then choose Connect."); });
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams p) {
                if (pending != null) pending.onReceiveValue(null);
                pending = cb;
                Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                try { startActivityForResult(i, PICK_FILE); }
                catch (ActivityNotFoundException e) { pending = null; return false; }
                return true;
            }
        });
        web.setDownloadListener((url, agent, disposition, mime, length) -> {
            if (!url.startsWith(server + "/d/")) return;
            String name = fileName(disposition, url, mime);
            DownloadManager.Request r = new DownloadManager.Request(Uri.parse(url)).setTitle(name).setDescription("Honey Bun")
                    .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                    .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
            saving.put(getSystemService(DownloadManager.class).enqueue(r), name);
            Toast.makeText(this, "Saving " + name + " in Downloads.", Toast.LENGTH_LONG).show();
        });
        LinearLayout box = new LinearLayout(this);
        box.addView(web, new LinearLayout.LayoutParams(-1, -1));
        keepClear(box, 0);
        setContentView(box);
        web.loadUrl(home.toString());
    }

    /** The real name: the server sends it as filename*=UTF-8''... */
    static String fileName(String disposition, String url, String mime) {
        int i = disposition == null ? -1 : disposition.indexOf("filename*=UTF-8''");
        String n = i < 0 ? URLUtil.guessFileName(url, disposition, mime) : Uri.decode(disposition.substring(i + 17).split(";")[0]);
        n = n.replaceAll("[\\\\/:*?\"<>|\\p{Cntrl}]", "_");
        return n.isEmpty() || n.startsWith(".") ? "file" + n : n;
    }

    private void tellSaved(long id) {
        String name = saving.remove(id);
        if (name == null) return;
        DownloadManager dm = getSystemService(DownloadManager.class);
        boolean ok = false;
        try (android.database.Cursor c = dm.query(new DownloadManager.Query().setFilterById(id))) {
            if (c != null && c.moveToFirst()) ok = c.getInt(c.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS)) == DownloadManager.STATUS_SUCCESSFUL;
        }
        if (!ok) { Toast.makeText(this, name + " could not be saved. Please try again.", Toast.LENGTH_LONG).show(); return; }
        if (isFinishing()) return;
        String mime = dm.getMimeTypeForDownloadedFile(id), ext = name.substring(name.lastIndexOf('.') + 1).toLowerCase(java.util.Locale.ROOT);
        String better = android.webkit.MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext);
        final String type = better != null ? better : mime;
        AlertDialog.Builder d = new AlertDialog.Builder(this).setTitle(name).setMessage(name + " is saved in Downloads.").setNegativeButton("Close", null);
        if (!ext.equals("apk")) d.setPositiveButton("Open it", (x, w) -> {
            try { startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(dm.getUriForDownloadedFile(id), type).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)); }
            catch (ActivityNotFoundException e) { Toast.makeText(this, "There is no app on this phone to open that. It is in Downloads.", Toast.LENGTH_LONG).show(); }
        });
        d.show();
    }

    @Override protected void onActivityResult(int req, int res, Intent data) {
        if (req == PICK_FILE && pending != null) {
            Uri[] got = null;
            if (res == RESULT_OK && data != null) {
                if (data.getClipData() != null) {
                    got = new Uri[data.getClipData().getItemCount()];
                    for (int i = 0; i < got.length; i++) got[i] = data.getClipData().getItemAt(i).getUri();
                } else if (data.getData() != null) got = new Uri[] {data.getData()};
            }
            pending.onReceiveValue(got);
            pending = null;
        }
        super.onActivityResult(req, res, data);
    }

    // Back goes back in Honey Bun. At the start it asks what to do.
    @Override public void onBackPressed() {
        if (web == null) { super.onBackPressed(); return; }
        if (web.canGoBack()) { web.goBack(); return; }
        new AlertDialog.Builder(this).setTitle("Honey Bun")
                .setItems(new String[] {"Leave Honey Bun", "Change the address of the server", "Stay here"}, (d, w) -> {
                    if (w == 0) finish();
                    else if (w == 1) showSetup("");
                }).show();
    }

    @Override protected void onDestroy() {
        unregisterReceiver(saved);
        if (web != null) web.destroy();
        super.onDestroy();
    }
}
