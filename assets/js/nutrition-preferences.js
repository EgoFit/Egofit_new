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
        var patternSelect = form.querySelector('[name="dietary_pattern"]');
        var conditionalFields = root.querySelectorAll("[data-pattern-option]");

        function updatePatternFields() {
            if (!patternSelect) {
                return;
            }
            var pattern = String(patternSelect.value || "").trim();
            Array.prototype.forEach.call(conditionalFields, function (field) {
                var show = field.getAttribute("data-pattern-option") === pattern;
                field.hidden = !show;
                Array.prototype.forEach.call(field.querySelectorAll("select, input"), function (input) {
                    input.disabled = !show;
                });
            });
        }

        if (patternSelect) {
            patternSelect.addEventListener("change", updatePatternFields);
            updatePatternFields();
        }

        function fieldValue(name) {
            var el = form.querySelector('[name="' + name + '"]');
            return el ? String(el.value || "").trim() : "";
        }

        function checkedCount(name) {
            return form.querySelectorAll('[name="' + name + '"]:checked').length;
        }

        function selectedCount(name) {
            var el = form.querySelector('[name="' + name + '"]');
            return el && el.selectedOptions ? el.selectedOptions.length : 0;
        }

        function emitChange(element) {
            var event;
            if (typeof Event === "function") {
                event = new Event("change", { bubbles: true });
            } else {
                event = document.createEvent("HTMLEvents");
                event.initEvent("change", true, false);
            }
            element.dispatchEvent(event);
        }

        function normalizeSearchText(value) {
            return String(value || "")
                .toLocaleLowerCase()
                .replace(/ي/g, "ی")
                .replace(/ك/g, "ک")
                .replace(/[\u064B-\u065F\u0670]/g, "")
                .trim();
        }

        function enhanceFoodPicker(select) {
            var fieldGroup = select.closest(".field-group");
            var sourceLabel = fieldGroup && fieldGroup.querySelector("label[for='" + select.id + "']");
            var title = sourceLabel ? sourceLabel.textContent.trim() : "غذا";
            var picker = document.createElement("div");
            picker.className = "nutrition-food-picker";
            picker.setAttribute("data-food-picker", "");

            var selectedBox = document.createElement("div");
            selectedBox.className = "nutrition-food-picker__selected";
            selectedBox.setAttribute("aria-live", "polite");
            selectedBox.setAttribute("aria-relevant", "additions removals text");

            var searchLabel = document.createElement("label");
            searchLabel.className = "nutrition-food-picker__search-label";
            var searchCaption = document.createElement("span");
            searchCaption.textContent = "جستجو در " + title;
            var search = document.createElement("input");
            search.type = "search";
            search.className = "nutrition-food-picker__search";
            search.id = select.id + "_search";
            search.autocomplete = "off";
            search.placeholder = "نام غذا را جستجو کنید";
            search.setAttribute("aria-label", searchCaption.textContent);
            if (sourceLabel) {
                sourceLabel.setAttribute("for", search.id);
            }
            searchLabel.appendChild(searchCaption);
            searchLabel.appendChild(search);

            var optionsList = document.createElement("div");
            optionsList.className = "nutrition-food-picker__options";
            optionsList.setAttribute("role", "group");
            optionsList.setAttribute("aria-label", title);
            var emptyMessage = document.createElement("p");
            emptyMessage.className = "nutrition-food-picker__empty";
            emptyMessage.textContent = "غذایی با این نام پیدا نشد.";
            emptyMessage.hidden = true;

            var rows = [];
            Array.prototype.forEach.call(select.options, function (option) {
                if (!option.value) {
                    return;
                }
                var optionLabel = option.textContent.trim();
                var row = document.createElement("label");
                row.className = "nutrition-food-picker__option";
                var checkbox = document.createElement("input");
                checkbox.type = "checkbox";
                checkbox.value = option.value;
                checkbox.checked = option.selected;
                checkbox.setAttribute("aria-label", optionLabel);
                var text = document.createElement("span");
                text.textContent = optionLabel;
                row.appendChild(checkbox);
                row.appendChild(text);
                optionsList.appendChild(row);
                rows.push({ option: option, row: row, checkbox: checkbox, label: optionLabel });

                checkbox.addEventListener("change", function () {
                    option.selected = checkbox.checked;
                    renderSelected();
                    emitChange(select);
                });
            });

            function renderSelected() {
                while (selectedBox.firstChild) {
                    selectedBox.removeChild(selectedBox.firstChild);
                }
                var selectedRows = rows.filter(function (item) {
                    return item.option.selected;
                });
                var heading = document.createElement("span");
                heading.className = "nutrition-food-picker__selected-title";
                heading.textContent = selectedRows.length
                    ? "انتخاب‌شده‌ها (" + selectedRows.length + ")"
                    : "هنوز غذایی انتخاب نشده است";
                selectedBox.appendChild(heading);

                if (!selectedRows.length) {
                    return;
                }
                var chips = document.createElement("div");
                chips.className = "nutrition-food-picker__chips";
                selectedRows.forEach(function (item) {
                    var chip = document.createElement("span");
                    chip.className = "nutrition-food-picker__chip";
                    var name = document.createElement("span");
                    name.textContent = item.label;
                    var remove = document.createElement("button");
                    remove.type = "button";
                    remove.className = "nutrition-food-picker__remove";
                    remove.textContent = "×";
                    remove.setAttribute("aria-label", "حذف " + item.label + " از انتخاب‌ها");
                    remove.addEventListener("click", function () {
                        item.option.selected = false;
                        item.checkbox.checked = false;
                        renderSelected();
                        emitChange(select);
                        search.focus();
                    });
                    chip.appendChild(name);
                    chip.appendChild(remove);
                    chips.appendChild(chip);
                });
                selectedBox.appendChild(chips);
            }

            function filterOptions() {
                var query = normalizeSearchText(search.value);
                var visibleCount = 0;
                rows.forEach(function (item) {
                    var matches = !query || normalizeSearchText(item.label).indexOf(query) !== -1;
                    item.row.hidden = !matches;
                    item.checkbox.checked = item.option.selected;
                    if (matches) {
                        visibleCount += 1;
                    }
                });
                emptyMessage.hidden = visibleCount > 0;
            }

            search.addEventListener("input", filterOptions);
            picker.appendChild(selectedBox);
            picker.appendChild(searchLabel);
            picker.appendChild(optionsList);
            picker.appendChild(emptyMessage);
            select.parentNode.insertBefore(picker, select);
            select.hidden = true;
            select.setAttribute("aria-hidden", "true");
            select.tabIndex = -1;
            renderSelected();
            filterOptions();
        }

        Array.prototype.forEach.call(form.querySelectorAll("select[data-food-preference]"), enhanceFoodPicker);

        function computeCompletion() {
            var checks = [
                !!form.querySelector('[name="energy_goal"]:checked'),
                !!fieldValue("goal"),
                !!fieldValue("dietary_pattern"),
                !!fieldValue("meals_per_day"),
                !!fieldValue("training_time"),
                !!fieldValue("max_prep_minutes"),
                !!fieldValue("budget_level"),
                !!fieldValue("food_preferences")
                    || selectedCount("preferred_foods") > 0
                    || selectedCount("disliked_food_items") > 0,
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
