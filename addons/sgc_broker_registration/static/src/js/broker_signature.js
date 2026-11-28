/** Quotation-style signature widget for the broker registration declaration step.
 *  Modes (like Odoo's NameAndSignature on quotations):
 *    - Auto : the typed full name is rendered in a chosen script font
 *    - Draw : freehand with mouse / finger
 *    - Upload: load a signature image from a file
 *  The resulting PNG is posted as `signature_image` and saved by the controller
 *  as an ir.attachment "broker_signature.png" on the application, which the
 *  agreement report renders on the broker's signature line. */
/* global SignaturePad */
(function () {
    "use strict";

    var FONT_COLOR = "#1f2430";
    var DISPLAY_RATIO = 3.0;

    function loadSignaturePad() {
        if (window.SignaturePad) {
            return Promise.resolve();
        }
        return new Promise(function (resolve, reject) {
            var s = document.createElement("script");
            s.src = "/web/static/lib/signature_pad/signature_pad.umd.js";
            s.onload = resolve;
            s.onerror = reject;
            document.head.appendChild(s);
        });
    }

    function getFonts() {
        return fetch("/web/sign/get_fonts", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({jsonrpc: "2.0", method: "call", params: {}}),
        }).then(function (r) { return r.json(); })
          .then(function (res) { return (res && res.result) || []; })
          .catch(function () { return []; });
    }

    function escapeXml(s) {
        return String(s).replace(/[<>&'"]/g, function (c) {
            return {"<": "&lt;", ">": "&gt;", "&": "&amp;", "'": "&apos;", '"': "&quot;"}[c];
        });
    }

    function init() {
        var canvas = document.getElementById("broker_signature_pad");
        if (!canvas || !canvas.getContext) {
            return;
        }
        var nameInput = document.getElementById("declared_name");
        var hidden = document.getElementById("broker_signature_data");
        var form = canvas.closest("form");
        var autoBtn = document.getElementById("broker_sign_auto");
        var drawBtn = document.getElementById("broker_sign_draw");
        var loadBtn = document.getElementById("broker_sign_load");
        var clearBtn = document.getElementById("broker_sign_clear");
        var clearWrap = document.getElementById("broker_sign_clear_wrap");
        var fontsWrap = document.getElementById("broker_sign_fonts");
        var uploadBtn = document.getElementById("broker_sign_upload");
        var uploadWrap = document.getElementById("broker_sign_upload_wrap");
        var fileInput = document.getElementById("broker_sign_file");

        var mode = "auto";
        var fonts = [];
        var currentFont = 0;
        var pad = null;

        function resize() {
            var ratio = window.devicePixelRatio || 1;
            var cssWidth = canvas.parentNode.clientWidth || canvas.clientWidth || 520;
            var cssHeight = Math.round(cssWidth / DISPLAY_RATIO);
            canvas.style.height = cssHeight + "px";
            canvas.width = Math.round(cssWidth * ratio);
            canvas.height = Math.round(cssHeight * ratio);
            var ctx = canvas.getContext("2d");
            ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
            if (pad) {
                // keep stroke settings after a resize
            }
        }

        function cleanName() {
            return (nameInput && nameInput.value ? nameInput.value : "").replace(/\u00a0/g, " ").trim();
        }

        function svgText(fontB64, text) {
            var width = canvas.width || 600;
            var height = canvas.height || 200;
            var font = fontB64 || "";
            var svg =
                '<svg xmlns="http://www.w3.org/2000/svg" width="' + width + '" height="' + height + '">' +
                '<defs><style type="text/css">@font-face{font-family:"sigfont";' +
                'src:url(data:font/ttf;base64,' + font + ') format("woff");font-weight:normal;font-style:normal;}</style></defs>' +
                '<text x="50%" y="' + (height * 3 / 5) + '" font-size="' + (height * 3 / 5) + '"' +
                ' textLength="' + (width * 4 / 5) + '" lengthAdjust="spacingAndGlyphs"' +
                ' style="font-family:sigfont;stroke:none;fill:' + FONT_COLOR + ';"' +
                ' text-anchor="middle">' + escapeXml(text) + '</text></svg>';
            return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
        }

        function printImage(src) {
            return new Promise(function (resolve) {
                var ctx = canvas.getContext("2d");
                var img = new Image();
                img.onload = function () {
                    var cw = canvas.width, ch = canvas.height;
                    var r = (img.width / img.height) > (cw / ch) ? cw / img.width : ch / img.height;
                    ctx.clearRect(0, 0, cw, ch);
                    ctx.drawImage(img, (cw / 2) - (img.width * r / 2), (ch / 2) - (img.height * r / 2),
                                  img.width * r, img.height * r);
                    resolve();
                };
                img.onerror = function () { resolve(); };
                img.src = src;
            });
        }

        function drawCurrentName() {
            var text = cleanName();
            if (!text) {
                pad.clear();
                return;
            }
            var font = fonts[currentFont] || fonts[0] || "";
            printImage(svgText(font, text));
        }

        function setMode(newMode) {
            if (newMode === mode) { return; }
            mode = newMode;
            pad.clear();
            pad[mode === "draw" ? "on" : "off"]();
            autoBtn && autoBtn.classList.toggle("active", mode === "auto");
            drawBtn && drawBtn.classList.toggle("active", mode === "draw");
            loadBtn && loadBtn.classList.toggle("active", mode === "load");
            if (fontsWrap) { fontsWrap.classList.toggle("d-none", mode !== "auto"); }
            if (clearWrap) { clearWrap.classList.toggle("d-none", mode !== "draw"); }
            if (uploadWrap) { uploadWrap.classList.toggle("d-none", mode !== "load"); }
            if (mode === "auto") { drawCurrentName(); }
        }

        function buildFontList() {
            if (!fontsWrap || !fonts.length) { return; }
            fontsWrap.innerHTML = "";
            fonts.forEach(function (font, idx) {
                var img = document.createElement("img");
                img.src = svgText(font, "Signature");
                img.alt = "Style " + (idx + 1);
                img.style.cssText = "height:26px;cursor:pointer;padding:2px 4px;border-radius:4px;" +
                    (idx === currentFont ? "outline:2px solid #0d6efd;" : "");
                img.addEventListener("click", function () {
                    currentFont = idx;
                    Array.prototype.forEach.call(fontsWrap.children, function (c, i) {
                        c.style.outline = i === idx ? "2px solid #0d6efd" : "";
                    });
                    if (mode === "auto") { drawCurrentName(); }
                });
                fontsWrap.appendChild(img);
            });
        }

        loadSignaturePad().then(function () {
            pad = new SignaturePad(canvas, {
                penColor: FONT_COLOR,
                backgroundColor: "rgba(255,255,255,0)",
                minWidth: 2,
                maxWidth: 2,
            });
            resize();
            setMode("auto");
            return getFonts();
        }).then(function (f) {
            fonts = f || [];
            buildFontList();
            if (mode === "auto" && cleanName()) { drawCurrentName(); }
        }).catch(function () {
            buildFontList();
        });

        nameInput && nameInput.addEventListener("input", function () {
            if (mode === "auto") { drawCurrentName(); }
        });
        autoBtn && autoBtn.addEventListener("click", function (e) { e.preventDefault(); setMode("auto"); });
        drawBtn && drawBtn.addEventListener("click", function (e) { e.preventDefault(); setMode("draw"); });
        loadBtn && loadBtn.addEventListener("click", function (e) { e.preventDefault(); setMode("load"); });
        clearBtn && clearBtn.addEventListener("click", function (e) {
            e.preventDefault();
            if (pad) { pad.clear(); }
        });
        uploadBtn && uploadBtn.addEventListener("click", function (e) {
            e.preventDefault();
            fileInput && fileInput.click();
        });
        fileInput && fileInput.addEventListener("change", function (ev) {
            var file = ev.target.files && ev.target.files[0];
            if (!file) { return; }
            if (!/^image\//.test(file.type)) {
                ev.target.value = "";
                return;
            }
            var reader = new FileReader();
            reader.onload = function () { printImage(reader.result); };
            reader.readAsDataURL(file);
        });

        window.addEventListener("resize", function () {
            var wasAuto = mode === "auto";
            resize();
            if (pad && wasAuto) { drawCurrentName(); }
        });

        if (form) {
            form.addEventListener("submit", function () {
                if (!pad || pad.isEmpty()) { return; }
                hidden.value = canvas.toDataURL("image/png");
            });
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();