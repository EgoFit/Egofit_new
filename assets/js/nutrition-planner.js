(function () {
    "use strict";

    document.addEventListener("DOMContentLoaded", function () {
        var patternSelect = document.querySelector("[data-pattern-select]");
        var conditionalFields = document.querySelectorAll("[data-pattern-option]");
        function updatePatternFields() {
            if (!patternSelect) return;
            var pattern = patternSelect.value;
            conditionalFields.forEach(function (field) {
                var show = field.getAttribute("data-pattern-option") === pattern;
                field.hidden = !show;
                field.querySelectorAll("select,input").forEach(function (input) { input.disabled = !show; });
            });
        }
        if (patternSelect) {
            patternSelect.addEventListener("change", updatePatternFields);
            updatePatternFields();
        }

        var config = document.querySelector(".nutrition-planner-settings-form");
        var strip = document.querySelector(".nutrition-target-strip[data-tdee]");
        var liveCalories = strip && strip.querySelector("[data-live-calories]");
        var liveRequestedCalories = strip && strip.querySelector("[data-live-requested-calories]");
        var liveMainAllocation = strip && strip.querySelector("[data-live-main-allocation]");
        var liveSnackAllocation = strip && strip.querySelector("[data-live-snack-allocation]");
        var liveSnackCount = strip && strip.querySelector("[data-live-snack-count]");
        var energyGoal = config && config.querySelector('[name="energy_goal"]');
        var adjustment = config && config.querySelector('[name="calorie_adjustment"]');
        function updateCalories() {
            if (!strip || !liveCalories || !config) return;
            var tdee = parseFloat(strip.getAttribute("data-tdee"));
            if (!Number.isFinite(tdee)) return;
            var value = adjustment && adjustment.value;
            if (!value) {
                var goal = (energyGoal && energyGoal.value) || config.getAttribute("data-inherited-goal");
                value = goal === "loss" ? "minus_500" : goal === "gain" ? "plus_500" : "none";
            }
            var result = tdee;
            if (value === "minus_500") result -= 500;
            else if (value === "minus_1000") result -= 1000;
            else if (value === "minus_20") result *= 0.8;
            else if (value === "plus_500") result += 500;
            else if (value === "plus_1000") result += 1000;
            else if (value === "plus_20") result *= 1.2;
            var effective = Math.min(tdee, Math.max(0, result));
            var mealCount = parseInt((config.querySelector('[name="meals_per_day"]') || {}).value, 10) || 3;
            var snackCount = parseInt((config.querySelector('[name="snacks_per_day"]') || {}).value, 10) || 0;
            var trainingTime = (config.querySelector('[name="training_time"]') || {}).value || "none";
            var splitIndex = { morning: 1, noon: 1, afternoon: 2, evening: 2, night: 3 }[trainingTime] || 0;
            var effectiveSnackCount = snackCount + (splitIndex && snackCount >= splitIndex ? 1 : 0);
            var eventCount = mealCount + effectiveSnackCount;
            var roundingReserve = Math.min(Math.max(1, eventCount * 0.5), Math.max(1, effective * 0.005));
            var allocationBudget = Math.max(0, effective - roundingReserve);
            var mainAllocation = allocationBudget / (mealCount + 0.225 * effectiveSnackCount);
            var snackAllocation = mainAllocation * 0.225;
            if (liveRequestedCalories) liveRequestedCalories.textContent = Math.round(result);
            liveCalories.textContent = Math.round(effective);
            if (liveMainAllocation) liveMainAllocation.textContent = Math.round(mainAllocation);
            if (liveSnackAllocation) liveSnackAllocation.textContent = effectiveSnackCount ? Math.round(snackAllocation) : "—";
            if (liveSnackCount) liveSnackCount.textContent = String(effectiveSnackCount);
            strip.setAttribute("data-effective-calories", String(Math.round(effective)));
        }
        if (config) {
            config.addEventListener("change", updateCalories);
            updateCalories();

            config.querySelectorAll("[data-food-filter]").forEach(function (filter) {
                var fieldName = filter.getAttribute("data-food-filter");
                var select = config.querySelector('select[name="' + fieldName + '"]');
                if (!select) return;
                filter.addEventListener("input", function () {
                    var query = filter.value.trim().toLocaleLowerCase();
                    Array.from(select.options).forEach(function (option) {
                        option.hidden = query && !option.textContent.toLocaleLowerCase().includes(query);
                    });
                });
            });
        }

        var athleteForm = document.querySelector("[data-athlete-search-form]");
        var athleteInput = athleteForm && athleteForm.querySelector("[data-athlete-search]");
        var athleteResults = document.querySelector("[data-athlete-search-results]");
        var searchTimer = null;
        if (athleteForm && athleteInput && athleteResults) {
            athleteInput.addEventListener("input", function () {
                window.clearTimeout(searchTimer);
                var query = athleteInput.value.trim();
                if (query.length < 2) {
                    athleteResults.hidden = true;
                    athleteResults.replaceChildren();
                    return;
                }
                searchTimer = window.setTimeout(function () {
                    var endpoint = athleteForm.getAttribute("data-search-endpoint");
                    fetch(endpoint + "?q=" + encodeURIComponent(query), { credentials: "same-origin" })
                        .then(function (response) { return response.ok ? response.json() : Promise.reject(response); })
                        .then(function (payload) {
                            athleteResults.replaceChildren();
                            var results = payload.results || [];
                            if (!results.length) {
                                var empty = document.createElement("p");
                                empty.className = "nutrition-planner-search__empty";
                                empty.textContent = athleteForm.getAttribute("data-empty-label") || "پیدا نشد.";
                                athleteResults.appendChild(empty);
                            }
                            results.forEach(function (athlete) {
                                var link = document.createElement("a");
                                link.href = athlete.url;
                                link.className = "nutrition-athlete-result";
                                var avatar = document.createElement("span");
                                avatar.className = "nutrition-athlete-result__avatar";
                                avatar.textContent = (athlete.name || "?").slice(0, 1);
                                var details = document.createElement("span");
                                var name = document.createElement("strong");
                                name.textContent = athlete.name || "";
                                var contact = document.createElement("small");
                                contact.textContent = athlete.email || athlete.phone || "";
                                details.append(name, contact);
                                var arrow = document.createElement("span");
                                arrow.setAttribute("aria-hidden", "true");
                                arrow.textContent = "←";
                                link.append(avatar, details, arrow);
                                athleteResults.appendChild(link);
                            });
                            athleteResults.hidden = false;
                        })
                        .catch(function () { /* Keep the server-rendered search as a fallback. */ });
                }, 180);
            });
        }
    });
})();
