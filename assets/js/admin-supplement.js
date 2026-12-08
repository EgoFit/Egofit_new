(function () {
    "use strict";

    document.querySelectorAll("[data-supplement-translate]").forEach(function (form) {
        var csrfInput = form.querySelector('input[name="csrfmiddlewaretoken"]');
        var csrfToken = csrfInput ? csrfInput.value : "";
        var status = form.querySelector("[data-translate-status]");

        function showStatus(message, isError) {
            if (!status) return;
            status.textContent = message || "";
            status.classList.toggle("is-error", Boolean(isError));
            status.classList.toggle("is-success", Boolean(message) && !isError);
        }

        form.querySelectorAll("[data-translate-button]").forEach(function (button) {
            button.addEventListener("click", function () {
                var sourceName = button.dataset.sourceName;
                var source = sourceName === "__registry_name_en"
                    ? button.dataset.sourceValue
                    : (form.querySelector('[name="' + sourceName + '"]') || {}).value;
                var target = form.querySelector('[name="' + button.dataset.targetName + '"]');
                var url = form.dataset.translateUrl;
                if (!source || !String(source).trim() || !target || !url) {
                    showStatus("نام انگلیسی برای ترجمه در دسترس نیست.", true);
                    return;
                }
                button.disabled = true;
                showStatus("در حال ترجمه نام…", false);
                var body = new URLSearchParams({text: String(source).trim()});
                if (csrfToken) body.set("csrfmiddlewaretoken", csrfToken);
                fetch(url, {
                    method: "POST",
                    credentials: "same-origin",
                    headers: {
                        "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                        "X-CSRFToken": csrfToken,
                        "X-Requested-With": "XMLHttpRequest"
                    },
                    body: body.toString()
                }).then(function (response) {
                    return response.json().catch(function () { return {}; }).then(function (data) {
                        if (!response.ok || !data.ok) throw new Error(data.message || "ترجمه انجام نشد.");
                        return data;
                    });
                }).then(function (data) {
                    target.value = data.translation;
                    showStatus("ترجمه در فرم قرار گرفت؛ پیش از ذخیره آن را بازبینی کنید.", false);
                }).catch(function (error) {
                    showStatus(error.message, true);
                }).finally(function () {
                    button.disabled = false;
                });
            });
        });
    });
}());
