(function () {
    "use strict";

    function initRecorder(root) {
        var input = root.querySelector('input[type="file"]');
        var start = root.querySelector("[data-audio-start]");
        var stop = root.querySelector("[data-audio-stop]");
        var clear = root.querySelector("[data-audio-clear]");
        var status = root.querySelector("[data-audio-status]");
        var preview = root.querySelector("[data-audio-preview]");
        if (!input || !start || !stop || !status || !preview) return;

        var recorder = null;
        var stream = null;
        var chunks = [];
        var previewUrl = "";
        var durationTimer = 0;

        function setStatus(message) {
            status.textContent = message;
        }

        function releaseStream() {
            if (durationTimer) window.clearTimeout(durationTimer);
            durationTimer = 0;
            if (stream) stream.getTracks().forEach(function (track) { track.stop(); });
            stream = null;
        }

        function clearRecording() {
            input.value = "";
            if (previewUrl) window.URL.revokeObjectURL(previewUrl);
            previewUrl = "";
            preview.removeAttribute("src");
            preview.hidden = true;
            if (clear) clear.hidden = true;
            setStatus("ضبط یا فایل انتخاب‌شده حذف شد.");
        }

        function extensionFor(type) {
            if (type.indexOf("ogg") !== -1) return "ogg";
            if (type.indexOf("mp4") !== -1) return "m4a";
            if (type.indexOf("mpeg") !== -1) return "mp3";
            if (type.indexOf("wav") !== -1) return "wav";
            if (type.indexOf("aac") !== -1) return "aac";
            return "webm";
        }

        function showFile(file) {
            if (!file) return;
            if (previewUrl) window.URL.revokeObjectURL(previewUrl);
            previewUrl = window.URL.createObjectURL(file);
            preview.src = previewUrl;
            preview.hidden = false;
            if (clear) clear.hidden = false;
        }

        start.addEventListener("click", async function () {
            if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
                setStatus("ضبط صدا در این مرورگر در دسترس نیست؛ فایل صوتی را انتخاب کنید.");
                return;
            }

            start.disabled = true;
            setStatus("در انتظار اجازهٔ میکروفون…");
            try {
                stream = await navigator.mediaDevices.getUserMedia({ audio: true });
                var mimeTypes = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];
                var options = {};
                if (typeof MediaRecorder.isTypeSupported === "function") {
                    var supported = mimeTypes.find(function (type) { return MediaRecorder.isTypeSupported(type); });
                    if (supported) options.mimeType = supported;
                }
                chunks = [];
                recorder = new MediaRecorder(stream, options);
                recorder.addEventListener("dataavailable", function (event) {
                    if (event.data && event.data.size) chunks.push(event.data);
                });
                recorder.addEventListener("start", function () {
                    stop.disabled = false;
                    setStatus("ضبط در حال انجام است. حداکثر زمان ضبط پنج دقیقه است.");
                    durationTimer = window.setTimeout(function () {
                        if (recorder && recorder.state === "recording") recorder.stop();
                        setStatus("ضبط پس از پنج دقیقه متوقف شد.");
                    }, 5 * 60 * 1000);
                });
                recorder.addEventListener("stop", function () {
                    var mimeType = recorder.mimeType || "audio/webm";
                    var file = new File(chunks, "health-note." + extensionFor(mimeType), { type: mimeType });
                    var transfer = new DataTransfer();
                    transfer.items.add(file);
                    input.files = transfer.files;
                    showFile(file);
                    releaseStream();
                    start.disabled = false;
                    stop.disabled = true;
                    setStatus("ضبط آمادهٔ پخش و ذخیره است.");
                });
                recorder.start();
            } catch (error) {
                releaseStream();
                start.disabled = false;
                setStatus("دسترسی به میکروفون ممکن نشد. مجوز مرورگر را بررسی کنید یا فایل صوتی انتخاب کنید.");
            }
        });

        stop.addEventListener("click", function () {
            if (recorder && recorder.state === "recording") recorder.stop();
        });

        if (clear) clear.addEventListener("click", clearRecording);
        input.addEventListener("change", function () {
            if (input.files && input.files[0]) {
                showFile(input.files[0]);
                setStatus("فایل انتخاب شد و همراه سابقه سلامت ذخیره می‌شود.");
            }
        });

        var form = root.closest("form");
        form.addEventListener("submit", function (event) {
            if (!recorder || recorder.state !== "recording") return;
            event.preventDefault();
            var submitter = event.submitter;
            recorder.addEventListener("stop", function () {
                if (typeof form.requestSubmit === "function") {
                    if (submitter) form.requestSubmit(submitter);
                    else form.requestSubmit();
                } else {
                    form.submit();
                }
            }, { once: true });
            recorder.stop();
        });
    }

    document.addEventListener("DOMContentLoaded", function () {
        document.querySelectorAll("[data-audio-recorder]").forEach(initRecorder);
        var intake = document.getElementById("admin-user-intake");
        var hasIntakeStep = new URLSearchParams(window.location.search).has("intake_step");
        if (intake && (window.location.hash === "#admin-user-intake" || hasIntakeStep)) {
            intake.open = true;
            window.requestAnimationFrame(function () { intake.scrollIntoView({ block: "start" }); });
        }
    });
})();
