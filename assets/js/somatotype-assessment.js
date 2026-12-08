(function () {
    "use strict";

    var form = document.querySelector("[data-somatotype-form]");
    var dataElement = document.getElementById("somatotype-measurement-prefill");
    if (!form || !dataElement) return;

    var measurements;
    try {
        measurements = JSON.parse(dataElement.textContent || "{}");
    } catch (error) {
        return;
    }

    var dateSelect = form.querySelector("[data-somatotype-source-date]");
    var autoFilled = Object.create(null);
    var manuallyEdited = Object.create(null);
    var fieldSources = {
        height_cm: "دورسنجی",
        weight_kg: "دورسنجی",
        humerus_breadth_cm: "دورسنجی",
        femur_breadth_cm: "دورسنجی",
        flexed_arm_girth_cm: "دورسنجی",
        calf_girth_cm: "دورسنجی",
        triceps_skinfold_mm: "کالیپر",
        subscapular_skinfold_mm: "کالیپر",
        supraspinale_skinfold_mm: "کالیپر",
        medial_calf_skinfold_mm: "کالیپر"
    };

    Object.keys(fieldSources).forEach(function (name) {
        var input = form.elements.namedItem(name);
        if (!input) return;
        input.addEventListener("input", function () {
            manuallyEdited[name] = true;
            delete autoFilled[name];
            setIndicator(name, "", false);
        });
        input.addEventListener("change", function () {
            manuallyEdited[name] = true;
            delete autoFilled[name];
            setIndicator(name, "", false);
        });
    });

    function setIndicator(name, text, visible) {
        var wrapper = form.querySelector('[data-somatotype-field="' + name + '"]');
        if (!wrapper) return;
        var indicator = wrapper.querySelector("[data-source-indicator]");
        wrapper.classList.toggle("is-source-prefilled", Boolean(visible));
        if (!indicator) return;
        indicator.textContent = text;
        indicator.hidden = !visible;
    }

    function applySelectedDate() {
        if (!dateSelect) return;
        var selected = measurements[dateSelect.value];
        Object.keys(autoFilled).forEach(function (name) {
            var input = form.elements.namedItem(name);
            if (input && input.value === autoFilled[name] && !manuallyEdited[name]) {
                input.value = "";
                setIndicator(name, "", false);
            }
            delete autoFilled[name];
        });
        if (!selected) return;

        var assessmentDate = form.elements.namedItem("measured_on");
        if (assessmentDate && selected.measured_on) assessmentDate.value = selected.measured_on;

        Object.keys(selected.values || {}).forEach(function (name) {
            var input = form.elements.namedItem(name);
            var value = selected.values[name];
            if (!input || value === null || value === "" || manuallyEdited[name]) return;
            input.value = value;
            autoFilled[name] = value;
            setIndicator(name, "از " + fieldSources[name] + " در تاریخ انتخاب‌شده", true);
        });
    }

    if (dateSelect) {
        dateSelect.addEventListener("change", applySelectedDate);
        if (form.dataset.autofillOnLoad === "true" && dateSelect.value) applySelectedDate();
    }
})();
