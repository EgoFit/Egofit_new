/* Nutrition preferences page: completion meter, dirty-state save bar and
   accessible submit loading state. Progressive enhancement only. */
(function () {
    "use strict";

    document.addEventListener("DOMContentLoaded", function () {
        var root = document.querySelector("[data-nutrition-preferences]");
        if (!root) {
            return;
        }
        var form = root.querySelector("[data-nutrition-form]");
        var status = root.querySelector("[data-nutrition-status]");
        var submit = root.querySelector("[data-nutrition-submit]");
        var bar = root.querySelector("[data-nutrition-completion] .nutrition-completion__bar i");
        var value = root.querySelector("[data-nutrition-completion-value]");

        function fieldValue(name) {
            var el = form.querySelector('[name="' + name + '"]');
            return el ? String(el.value || "").trim() : "";
        }

        function checkedCount(name) {
            return form.querySelectorAll('[name="' + name + '"]:checked').length;
        }

        function computeCompletion() {
            var checks = [
                !!form.querySelector('[name="energy_goal"]:checked'),
                !!fieldValue("goal"),
                !!fieldValue("dietary_pattern"),
                !!fieldValue("meals_per_day"),
                !!fieldValue("training_time"),
                !!fieldValue("max_prep_minutes"),
                !!fieldValue("budget_level"),
                !!fieldValue("food_preferences"),
                checkedCount("structured_exclusions") > 0,
                checkedCount("cuisine_preferences") > 0,
            ];
            var done = checks.filter(Boolean).length;
            var pct = Math.round((done / checks.length) * 100);
            if (bar) {
                bar.style.width = pct + "%";
            }
            if (value) {
                value.textContent = pct + "%";
            }
        }

        var dirty = false;
        function markDirty() {
            if (dirty || !status) {
                return;
            }
            dirty = true;
            status.textContent = status.getAttribute("data-dirty-label") || status.textContent;
            status.classList.add("is-dirty");
        }

        form.addEventListener("input", function () {
            markDirty();
            computeCompletion();
        });
        form.addEventListener("change", function () {
            markDirty();
            computeCompletion();
        });

        form.addEventListener("submit", function () {
            if (submit) {
                submit.classList.add("is-loading");
                submit.setAttribute("aria-busy", "true");
                submit.disabled = true;
            }
        });

        computeCompletion();
    });
})();
