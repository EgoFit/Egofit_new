(function () {
    "use strict";

    var panel = document.querySelector("[data-nutrition-import]");
    var foodForm = document.querySelector("[data-nutrition-food-form]");
    if (!foodForm) return;

    var csrfInput = foodForm.querySelector('input[name="csrfmiddlewaretoken"]');
    var csrfToken = csrfInput ? csrfInput.value : "";
    var status = panel ? panel.querySelector("[data-status]") : foodForm.querySelector("[data-translate-status]");

    function setStatus(message, isError) {
        if (!status) return;
        status.textContent = message || "";
        status.classList.toggle("is-error", Boolean(isError));
        status.classList.toggle("is-success", Boolean(message) && !isError);
    }

    function post(url, values) {
        var body = new URLSearchParams(values);
        if (csrfToken) body.set("csrfmiddlewaretoken", csrfToken);
        return fetch(url, {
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
                if (!response.ok || !data.ok) throw new Error(data.message || "درخواست انجام نشد.");
                return data;
            });
        });
    }

    function field(name) {
        return foodForm.querySelector('[name="' + name + '"]');
    }

    function translateName(text, showStatus) {
        var translateUrl = foodForm.dataset.translateUrl;
        if (!text || !translateUrl) return Promise.reject(new Error("نام انگلیسی برای ترجمه وارد کنید."));
        if (showStatus && status) setStatus("در حال ترجمه نام…", false);
        return post(translateUrl, { text: text }).then(function (data) {
            var nameField = field("name");
            if (nameField) nameField.value = data.translation;
            if (showStatus && status) setStatus("ترجمه در فیلد نام قرار گرفت؛ آن را بازبینی کنید.", false);
            return data.translation;
        });
    }

    var translateButton = foodForm.querySelector("[data-translate-button]");
    if (translateButton) {
        translateButton.addEventListener("click", function () {
            var nameEn = field("name_en");
            translateButton.disabled = true;
            translateName(nameEn ? nameEn.value.trim() : "", true).catch(function (error) {
                setStatus(error.message, true);
            }).finally(function () {
                translateButton.disabled = false;
            });
        });
    }

    if (!panel) return;

    var searchForm = panel.querySelector("[data-food-search]");
    var provider = panel.querySelector("[data-provider]");
    var query = panel.querySelector("[data-query]");
    var searchButton = panel.querySelector("[data-search-button]");
    var results = panel.querySelector("[data-results]");

    function renderResults(items) {
        results.replaceChildren();
        if (!items.length) {
            setStatus("نتیجه‌ای پیدا نشد. نام یا منبع دیگری را امتحان کنید.", false);
            return;
        }
        items.forEach(function (item) {
            var card = document.createElement("article");
            card.className = "nutrition-import-result";
            var heading = document.createElement("strong");
            heading.textContent = item.name_en;
            var subtitle = document.createElement("p");
            subtitle.textContent = item.subtitle || "";
            var button = document.createElement("button");
            button.type = "button";
            button.className = "admin-secondary-btn admin-secondary-btn--small";
            button.dataset.candidateToken = item.token;
            button.textContent = item.already_imported ? "قبلاً وارد شده" : "انتخاب و پیش‌نمایش";
            button.disabled = Boolean(item.already_imported);
            card.append(heading, subtitle, button);
            if (item.already_imported) {
                var duplicate = document.createElement("span");
                duplicate.className = "nutrition-import-duplicate";
                duplicate.textContent = "این شناسه پیش‌تر در کتابخانه ثبت شده است.";
                card.appendChild(duplicate);
            }
            results.appendChild(card);
        });
        setStatus("یک نتیجه را برای دریافت مقادیر انتخاب کنید.", false);
    }

    searchForm.addEventListener("submit", function (event) {
        event.preventDefault();
        results.replaceChildren();
        var searchTerm = query.value.trim();
        if (searchTerm.length < 2) {
            setStatus("برای جستجو دست‌کم دو نویسه وارد کنید.", true);
            query.focus();
            return;
        }
        searchButton.disabled = true;
        setStatus("در حال جستجو…", false);
        post(panel.dataset.lookupUrl, { provider: provider.value, query: searchTerm })
            .then(function (data) { renderResults(data.results || []); })
            .catch(function (error) { setStatus(error.message, true); })
            .finally(function () { searchButton.disabled = false; });
    });

    results.addEventListener("click", function (event) {
        var button = event.target.closest("[data-candidate-token]");
        if (!button || button.disabled) return;
        button.disabled = true;
        setStatus("در حال دریافت جزئیات و تکمیل فرم…", false);
        post(panel.dataset.previewUrl, { token: button.dataset.candidateToken })
            .then(function (data) {
                var food = data.food || {};
                ["name_en", "serving_description", "serving_grams", "calories_kcal", "protein_g", "carbs_g", "fat_g", "fiber_g"].forEach(function (name) {
                    var target = field(name);
                    if (target && food[name] !== undefined) target.value = food[name];
                });
                Object.keys(food.micronutrients || {}).forEach(function (name) {
                    var target = field(name);
                    if (target) target.value = food.micronutrients[name];
                });
                var category = field("category");
                if (category && !category.value) category.value = "other";
                var isActive = field("is_active");
                var isReviewed = field("is_reviewed");
                if (isActive) isActive.checked = false;
                if (isReviewed) isReviewed.checked = false;
                var token = field("import_token");
                if (token) token.value = food.import_token || "";
                var englishName = field("name_en");
                if (englishName && englishName.value) {
                    return translateName(englishName.value, false).then(function () {
                        setStatus("مقادیر تکمیل شدند. نام و داده‌ها را بازبینی و سپس ذخیره کنید؛ رکورد وارداتی غیرفعال می‌ماند.", false);
                    }).catch(function () {
                        setStatus("مقادیر تکمیل شدند. ترجمه خودکار در دسترس نبود؛ نام فارسی را دستی وارد کنید و داده‌ها را بازبینی کنید.", false);
                    });
                }
                setStatus("مقادیر تکمیل شدند. نام و داده‌ها را بازبینی و سپس ذخیره کنید.", false);
            })
            .catch(function (error) {
                button.disabled = false;
                setStatus(error.message, true);
            });
    });
}());
