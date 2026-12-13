/* Shared coach/admin nutrition plan row editor. The server remains the source
   of truth for validation and plan totals. */
(function () {
    "use strict";

    document.addEventListener("DOMContentLoaded", function () {
        var root = document.querySelector("[data-nutrition-plan-editor]");
        if (!root) return;

        var dragWrap = root.querySelector(".nutrition-plan-table-wrap");
        if (dragWrap) {
            var dragPointerId = null;
            var dragStartX = 0;
            var dragStartOffset = 0;
            var isDraggingTable = false;
            var suppressDragClick = false;
            var rtlScrollMode = null;

            function detectRtlScrollMode() {
                var outer = document.createElement("div");
                var inner = document.createElement("div");
                outer.dir = "rtl";
                outer.style.cssText = "position:absolute;top:-1000px;width:4px;height:1px;overflow:scroll;";
                inner.style.cssText = "width:8px;height:1px;";
                outer.appendChild(inner);
                document.body.appendChild(outer);
                var mode;
                if (outer.scrollLeft > 0) {
                    mode = "default";
                } else {
                    outer.scrollLeft = 1;
                    mode = outer.scrollLeft === 0 ? "negative" : "reverse";
                }
                outer.remove();
                return mode;
            }

            function logicalScrollOffset() {
                var max = Math.max(0, dragWrap.scrollWidth - dragWrap.clientWidth);
                if (window.getComputedStyle(dragWrap).direction !== "rtl") return dragWrap.scrollLeft;
                if (!rtlScrollMode) rtlScrollMode = detectRtlScrollMode();
                if (rtlScrollMode === "negative") return -dragWrap.scrollLeft;
                if (rtlScrollMode === "reverse") return dragWrap.scrollLeft;
                return max - dragWrap.scrollLeft;
            }

            function setLogicalScrollOffset(offset) {
                var max = Math.max(0, dragWrap.scrollWidth - dragWrap.clientWidth);
                var bounded = Math.max(0, Math.min(max, offset));
                if (window.getComputedStyle(dragWrap).direction !== "rtl") {
                    dragWrap.scrollLeft = bounded;
                    return;
                }
                if (!rtlScrollMode) rtlScrollMode = detectRtlScrollMode();
                if (rtlScrollMode === "negative") dragWrap.scrollLeft = -bounded;
                else if (rtlScrollMode === "reverse") dragWrap.scrollLeft = bounded;
                else dragWrap.scrollLeft = max - bounded;
            }

            function finishTableDrag(event) {
                if (dragPointerId === null || (event && event.pointerId !== dragPointerId)) return;
                if (isDraggingTable) {
                    suppressDragClick = true;
                    window.setTimeout(function () { suppressDragClick = false; }, 0);
                }
                dragWrap.classList.remove("is-mouse-dragging");
                dragPointerId = null;
                isDraggingTable = false;
            }

            dragWrap.addEventListener("pointerdown", function (event) {
                if (!window.matchMedia("(min-width: 970px)").matches) return;
                if (event.pointerType !== "mouse" || event.button !== 0) return;
                if (event.target.closest("input, select, textarea, button, a, [contenteditable='true'], [data-no-drag]")) return;
                if (dragWrap.scrollWidth <= dragWrap.clientWidth + 1) return;
                dragPointerId = event.pointerId;
                dragStartX = event.clientX;
                dragStartOffset = logicalScrollOffset();
            });

            window.addEventListener("pointermove", function (event) {
                if (dragPointerId === null || event.pointerId !== dragPointerId) return;
                var deltaX = event.clientX - dragStartX;
                if (!isDraggingTable && Math.abs(deltaX) < 5) return;
                if (!isDraggingTable) {
                    isDraggingTable = true;
                    dragWrap.classList.add("is-mouse-dragging");
                    if (window.getSelection) window.getSelection().removeAllRanges();
                }
                event.preventDefault();
                setLogicalScrollOffset(dragStartOffset - deltaX);
            }, { passive: false });

            window.addEventListener("pointerup", finishTableDrag);
            window.addEventListener("pointercancel", finishTableDrag);
            window.addEventListener("blur", function () { finishTableDrag(); });
            dragWrap.addEventListener("click", function (event) {
                if (!suppressDragClick) return;
                event.preventDefault();
                event.stopPropagation();
                suppressDragClick = false;
            }, true);
        }

        var form = root.querySelector("[data-plan-form]");
        var rows = root.querySelector("[data-plan-rows]");
        var template = root.querySelector("[data-plan-row-template]") || document.querySelector("[data-plan-row-template]");
        var dialog = root.querySelector("[data-food-dialog]") || document.querySelector("[data-food-dialog]");
        var search = dialog && dialog.querySelector("[data-food-search]");
        var foodMealFilter = dialog && dialog.querySelector("[data-food-meal-filter]");
        var results = dialog && dialog.querySelector("[data-food-results]");
        var dialogMessage = dialog && dialog.querySelector("[data-food-dialog-message]");
        var foodScript = document.getElementById("nutrition-food-library");
        var foods = [];
        try { foods = foodScript ? JSON.parse(foodScript.textContent || "[]") : []; } catch (error) { foods = []; }
        var foodById = new Map(foods.map(function (food) { return [String(food.id), food]; }));
        var compare = root.querySelector("[data-plan-compare]");
        var actionInput = root.querySelector("[data-plan-action]");
        var currentDayInput = root.querySelector("[data-current-day]");
        var currentDayLabel = root.querySelector("[data-current-day-label]");
        var daySelect = root.querySelector("[data-day-select]");
        var dayTabs = Array.from(root.querySelectorAll("[data-day-tab]"));
        var activeDay = parseInt((currentDayInput && currentDayInput.value) || "1", 10) || 1;
        var pendingRow = null;
        var pendingMeal = "all";
        var activeMealView = "all";
        var dirty = false;
        var submitting = false;
        var savebar = root.querySelector("[data-savebar]");
        var itemsJson = form && form.querySelector("[data-items-json]");
        var status = savebar && savebar.querySelector(".nutrition-savebar__status");
        var initialStatus = status ? status.textContent.trim() : "";

        function setDirty() {
            if (dirty) return;
            dirty = true;
            if (savebar) savebar.classList.add("is-dirty");
            if (status) status.textContent = "تغییرات ذخیره نشده";
        }

        function clearDirty() {
            dirty = false;
            if (savebar) savebar.classList.remove("is-dirty");
            if (status) status.textContent = initialStatus;
        }

        function round(value, places) {
            var factor = Math.pow(10, places || 1);
            return String(Math.round((value + Number.EPSILON) * factor) / factor);
        }

        function numberValue(value) {
            if (value === null || value === undefined || String(value).trim() === "") return null;
            var parsed = Number(value);
            return Number.isFinite(parsed) ? parsed : null;
        }

        function setMacro(row, key, value) {
            var input = row.querySelector('[data-macro="' + key + '"]');
            if (!input) return;
            input.value = value === null || value === undefined ? "" : round(Number(value), key === "sugar-alcohols" ? 2 : 1);
        }

        function setMacroSource(row, source) {
            var input = row.querySelector("[data-macros-source]");
            var label = row.querySelector("[data-macro-state]");
            if (input) input.value = source;
            if (label) label.textContent = source === "auto" ? "خودکار" : "دستی";
            row.classList.toggle("has-manual-macros", source !== "auto");
        }

        function setMessage(message) {
            if (dialogMessage) dialogMessage.textContent = message;
        }

        function groupForMeal(meal) {
            if (meal === "breakfast" || meal === "lunch" || meal === "dinner" || meal === "snack") return meal;
            if (String(meal || "").indexOf("snack_") === 0 || meal === "pre_workout" || meal === "post_workout") return "snack";
            return "other";
        }

        function syncMealColor(row) {
            var meal = row && row.querySelector('[name="item_meal"]');
            if (row && meal) row.setAttribute("data-meal-key", meal.value || "");
        }

        function foodMatchesMeal(food, meal) {
            if (!food || !meal || meal === "all") return true;
            var groups = Array.isArray(food.meal_groups) ? food.meal_groups : [];
            return groups.indexOf(meal) !== -1;
        }

        function allowedMealValues(food) {
            return food && Array.isArray(food.meal_values)
                ? food.meal_values.map(String)
                : null;
        }

        function updateRowMealChoices(row, food, normalize) {
            var select = row && row.querySelector('[name="item_meal"]');
            if (!select) return false;
            var allowed = allowedMealValues(food);
            Array.from(select.options).forEach(function (option) {
                option.disabled = Boolean(allowed && allowed.indexOf(option.value) === -1);
            });
            if (!allowed) return false;
            var current = select.value;
            if (allowed.indexOf(current) !== -1 || !normalize) return false;
            var fallback = food.meal && allowed.indexOf(String(food.meal)) !== -1
                ? String(food.meal)
                : allowed[0];
            select.value = fallback;
            return select.value !== current;
        }

        function roleRank(food, meal) {
            if (food && food.role_ranks && Number.isFinite(Number(food.role_ranks[meal]))) {
                return Number(food.role_ranks[meal]);
            }
            var ranks = {
                breakfast: ["carb_main", "protein_main", "dairy", "fruit", "fat", "vegetable", "snack", "beverage"],
                lunch: ["protein_main", "carb_main", "vegetable", "fat", "fruit", "dairy", "beverage", "snack"],
                dinner: ["protein_main", "vegetable", "carb_main", "fat", "fruit", "dairy", "beverage", "snack"],
                snack: ["snack", "fruit", "dairy", "protein_main", "carb_main", "fat", "beverage", "vegetable"]
            };
            var order = ranks[meal] || [];
            var index = order.indexOf(food.plan_role || "");
            return index < 0 ? order.length : index;
        }

        function scaleFood(food, grams) {
            if (!food || grams === null) return null;
            var divisor = 100;
            if (food.nutrition_basis === "per_serving") {
                divisor = numberValue(food.serving_grams);
                if (!divisor || divisor <= 0) return null;
            }
            var ratio = grams / divisor;
            return {
                calories: numberValue(food.calories) === null ? null : numberValue(food.calories) * ratio,
                protein: numberValue(food.protein) === null ? null : numberValue(food.protein) * ratio,
                carbs: numberValue(food.carbs) === null ? null : numberValue(food.carbs) * ratio,
                fat: numberValue(food.fat) === null ? null : numberValue(food.fat) * ratio,
                fiber: numberValue(food.fiber) === null ? null : numberValue(food.fiber) * ratio,
                "sugar-alcohols": numberValue(food.sugar_alcohols) === null ? null : numberValue(food.sugar_alcohols) * ratio
            };
        }

        function syncAmount(row, food) {
            var amount = row.querySelector('[name="item_amount"]');
            var gramsInput = row.querySelector("[data-grams]");
            if (!amount || !gramsInput || !food) return;
            var grams = numberValue(gramsInput.value);
            if (grams === null) return;
            var serving = numberValue(food.serving_grams);
            var unit = food.amount || "واحد";
            if (serving && serving > 0) {
                var count = grams / serving;
                amount.value = round(grams, 1) + " گرم · " + round(count, 2) + " × " + unit;
            } else {
                amount.value = round(grams, 1) + " گرم";
            }
        }

        function recalculateRow(row, announce) {
            var foodId = row.querySelector('[name="item_food_id"]');
            var gramsInput = row.querySelector("[data-grams]");
            var food = foodById.get(String(foodId && foodId.value));
            var grams = numberValue(gramsInput && gramsInput.value);
            if (!food) {
                if (announce) setMessage("ابتدا غذا را از کتابخانه انتخاب کنید.");
                return false;
            }
            if (grams === null || grams < 0) {
                if (announce) setMessage("وزن معتبر را به گرم وارد کنید.");
                return false;
            }
            var scaled = scaleFood(food, grams);
            if (!scaled) {
                if (announce) setMessage("وزن واحد مصرف این غذا ثبت نشده است؛ ماکروها بدون تغییر باقی ماندند.");
                return false;
            }
            Object.keys(scaled).forEach(function (key) { setMacro(row, key, scaled[key]); });
            setMacroSource(row, "auto");
            syncAmount(row, food);
            if (announce) setMessage("ماکروها بر اساس " + round(grams, 1) + " گرم محاسبه شدند.");
            return true;
        }

        function optionFood(option) {
            if (!option) return null;
            var existing = foodById.get(String(option.value));
            if (existing) return existing;
            return {
                id: option.value,
                name: option.getAttribute("data-name") || option.textContent.trim(),
                amount: option.getAttribute("data-amount") || "",
                serving_grams: numberValue(option.getAttribute("data-serving-grams")),
                nutrition_basis: option.getAttribute("data-nutrition-basis") || "per_100_g",
                calories: option.getAttribute("data-calories"),
                protein: option.getAttribute("data-protein"),
                carbs: option.getAttribute("data-carbs"),
                fat: option.getAttribute("data-fat"),
                fiber: option.getAttribute("data-fiber"),
                sugar_alcohols: option.getAttribute("data-sugar-alcohols"),
                meal: option.getAttribute("data-meal") || "lunch"
            };
        }

        function fillRowFromFood(row, food, targetMeal) {
            if (!row || !food) return;
            var foodId = row.querySelector('[name="item_food_id"]');
            var name = row.querySelector('[name="item_name"]');
            var gramsInput = row.querySelector("[data-grams]");
            if (foodId) foodId.value = food.id;
            if (name) name.value = food.name || "";
            var grams = numberValue(food.serving_grams);
            if (!grams || grams <= 0) grams = 100;
            if (gramsInput) gramsInput.value = round(grams, 1);
            var meal = row.querySelector('[name="item_meal"]');
            var allowed = allowedMealValues(food);
            var requestedMeal = targetMeal && targetMeal !== "all" ? String(targetMeal) : String(food.meal || "lunch");
            if (allowed && allowed.indexOf(requestedMeal) === -1) {
                requestedMeal = allowed.indexOf(String(food.meal || "")) !== -1 ? String(food.meal) : allowed[0];
            }
            if (meal) meal.value = requestedMeal;
            updateRowMealChoices(row, food, true);
            syncMealColor(row);
            setMacroSource(row, "auto");
            syncAmount(row, food);
            recalculateRow(row, false);
            if (food.nutrition_basis === "per_serving" && (!numberValue(food.serving_grams) || numberValue(food.serving_grams) <= 0)) {
                setMessage("وزن واحد مصرف این غذا ثبت نشده است؛ ماکروها بدون تغییر باقی ماندند.");
            }
        }

        function addRowFromTemplate(mealValue) {
            if (!template || !rows) return null;
            var row = template.content.firstElementChild.cloneNode(true);
            var dayInput = row.querySelector('[name="item_day_number"]');
            var dayChip = row.querySelector(".nutrition-plan-day-chip");
            if (dayInput) dayInput.value = String(activeDay);
            if (dayChip) dayChip.textContent = "روز " + activeDay;
            row.setAttribute("data-day-row", String(activeDay));
            var mealSelect = row.querySelector('[name="item_meal"]');
            if (mealSelect && mealValue && mealValue !== "all") mealSelect.value = mealValue;
            syncMealColor(row);
            rows.appendChild(row);
            showDay(activeDay);
            applyMealFilter();
            setDirty();
            return row;
        }

        function optionalNumeric(row, macro) {
            var input = row.querySelector('[data-macro="' + macro + '"]');
            return input ? numberValue(input.value) : null;
        }

        function numeric(row, macro) {
            return optionalNumeric(row, macro) || 0;
        }

        function showValue(cell, value) {
            if (cell) cell.textContent = value === null ? "—" : round(value, 2);
        }

        function updateTotals() {
            var totals = { calories: 0, protein: 0, carbs: 0, fat: 0, fiber: 0, sugarAlcohols: 0, netCarbs: 0 };
            var allFiberKnown = true;
            var allSugarAlcoholsKnown = true;
            var allNetCarbsKnown = true;
            rows.querySelectorAll(".nutrition-plan-row").forEach(function (row) {
                if (row.hidden) return;
                totals.calories += numeric(row, "calories");
                totals.protein += numeric(row, "protein");
                totals.carbs += numeric(row, "carbs");
                totals.fat += numeric(row, "fat");
                var fiber = optionalNumeric(row, "fiber");
                var sugarAlcohols = optionalNumeric(row, "sugar-alcohols");
                if (fiber === null) allFiberKnown = false; else totals.fiber += fiber;
                if (sugarAlcohols === null) allSugarAlcoholsKnown = false; else totals.sugarAlcohols += sugarAlcohols;
                var rowNetCell = row.querySelector("[data-row-net-carbs]");
                if (fiber === null || sugarAlcohols === null) {
                    allNetCarbsKnown = false;
                    showValue(rowNetCell, null);
                } else {
                    var netCarbs = Math.max(0, numeric(row, "carbs") - fiber - sugarAlcohols);
                    totals.netCarbs += netCarbs;
                    showValue(rowNetCell, netCarbs);
                }
            });
            ["calories", "protein", "carbs", "fat"].forEach(function (key) {
                var cell = root.querySelector("[data-total-" + key + "]");
                if (cell) cell.textContent = round(totals[key], 1);
            });
            showValue(root.querySelector("[data-total-fiber]"), allFiberKnown ? totals.fiber : null);
            showValue(root.querySelector("[data-total-sugar-alcohols]"), allSugarAlcoholsKnown ? totals.sugarAlcohols : null);
            showValue(root.querySelector("[data-total-net-carbs]"), allNetCarbsKnown ? totals.netCarbs : null);
            if (compare) {
                var target = numberValue(compare.getAttribute("data-target-calories"));
                if (target !== null) {
                    var diff = Math.round(totals.calories - target);
                    compare.textContent = diff === 0 ? (compare.getAttribute("data-match-label") || "") : (diff > 0 ? "+" : "") + diff + " kcal";
                }
            }
        }

        function showDay(day) {
            var count = dayTabs.length || (daySelect ? daySelect.options.length : 1);
            activeDay = Math.min(Math.max(parseInt(day, 10) || 1, 1), Math.max(count, 1));
            if (currentDayInput) currentDayInput.value = String(activeDay);
            if (currentDayLabel) currentDayLabel.textContent = "روز " + activeDay;
            if (daySelect) daySelect.value = String(activeDay);
            dayTabs.forEach(function (button) {
                button.classList.toggle("is-active", parseInt(button.getAttribute("data-day-tab"), 10) === activeDay);
            });
            rows.querySelectorAll(".nutrition-plan-row").forEach(function (row) {
                var dayInput = row.querySelector('[name="item_day_number"]');
                var rowDay = parseInt(dayInput ? dayInput.value : row.getAttribute("data-day-row"), 10) || 1;
                row.setAttribute("data-day-row", String(rowDay));
                row.hidden = dayTabs.length > 0 && rowDay !== activeDay;
            });
            updateMealCounts();
            applyMealFilter();
            updateTotals();
        }

        function openDialog(row, requestedMeal) {
            if (!dialog) return;
            pendingRow = row;
            var rowMeal = row && row.querySelector('[name="item_meal"]');
            pendingMeal = rowMeal ? rowMeal.value : (requestedMeal || "all");
            var mealFilterValue = rowMeal ? groupForMeal(rowMeal.value) : pendingMeal;
            if (foodMealFilter) foodMealFilter.value = mealFilterValue;
            if (search) search.value = "";
            renderFoodResults("");
            setMessage(mealFilterValue === "all"
                ? "یک وعده انتخاب کنید یا همهٔ غذاها را جستجو کنید."
                : "غذاهای مناسب این وعده بر اساس نقش تغذیه‌ای مرتب شده‌اند.");
            if (typeof dialog.showModal === "function") dialog.showModal();
            else dialog.setAttribute("open", "open");
            if (search) search.focus();
        }

        function renderFoodResults(query) {
            if (!results) return;
            var normalized = (query || "").trim().toLocaleLowerCase();
            var selectedMeal = foodMealFilter ? foodMealFilter.value : "all";
            var matches = foods.filter(function (food) {
                var matchesSearch = !normalized || (food.name + " " + (food.description || "") + " " + (food.plan_role_label || "")).toLocaleLowerCase().includes(normalized);
                return matchesSearch && foodMatchesMeal(food, selectedMeal);
            });
            matches.sort(function (a, b) {
                var rankDifference = roleRank(a, selectedMeal) - roleRank(b, selectedMeal);
                return rankDifference || String(a.name || "").localeCompare(String(b.name || ""), "fa");
            });
            matches = matches.slice(0, 100);
            results.replaceChildren();
            if (!matches.length) {
                var empty = document.createElement("p");
                empty.className = "nutrition-planner-note";
                empty.textContent = selectedMeal === "all"
                    ? "غذایی پیدا نشد."
                    : "غذای بازبینی‌شده‌ای برای این وعده ثبت نشده است؛ «همهٔ غذاها» را انتخاب کنید.";
                results.appendChild(empty);
                return;
            }
            matches.forEach(function (food) {
                var button = document.createElement("button");
                button.type = "button";
                button.className = "nutrition-food-result";
                button.setAttribute("data-food-id", String(food.id));
                var title = document.createElement("strong");
                title.textContent = food.name;
                var detail = document.createElement("small");
                detail.textContent = [food.plan_role_label, food.description].filter(Boolean).join(" · ");
                button.append(title, detail);
                results.appendChild(button);
            });
        }

        function closeDialog() {
            if (!dialog) return;
            if (typeof dialog.close === "function") dialog.close();
            else dialog.removeAttribute("open");
        }

        root.querySelectorAll("[data-open-add-food]").forEach(function (button) {
            button.addEventListener("click", function () {
                openDialog(null, activeMealView === "all" ? "all" : activeMealView);
            });
        });
        root.querySelectorAll("[data-close-food-dialog]").forEach(function (button) {
            button.addEventListener("click", closeDialog);
        });
        if (search) search.addEventListener("input", function () { renderFoodResults(search.value); });
        if (foodMealFilter) foodMealFilter.addEventListener("change", function () {
            pendingMeal = foodMealFilter.value;
            renderFoodResults(search ? search.value : "");
            setMessage(foodMealFilter.value === "all"
                ? "همهٔ غذاهای فعال و بازبینی‌شده نمایش داده می‌شوند."
                : "غذاهای مناسب این وعده بر اساس نقش تغذیه‌ای مرتب شده‌اند.");
        });
        if (results) results.addEventListener("click", function (event) {
            var button = event.target.closest("[data-food-id]");
            if (!button) return;
            var food = foodById.get(button.getAttribute("data-food-id"));
            var row = pendingRow || addRowFromTemplate(pendingMeal);
            if (row && food) {
                var currentMeal = pendingRow
                    ? ((pendingRow.querySelector('[name="item_meal"]') || {}).value || pendingMeal)
                    : "";
                var targetMeal = pendingRow
                    ? (pendingMeal !== "all" && groupForMeal(pendingMeal) !== groupForMeal(currentMeal) ? pendingMeal : currentMeal)
                    : pendingMeal;
                fillRowFromFood(row, food, targetMeal);
                updateMealCounts();
                applyMealFilter();
                setDirty();
                updateTotals();
            }
            pendingRow = null;
            closeDialog();
        });
        if (dialog) dialog.addEventListener("click", function (event) {
            if (event.target === dialog) closeDialog();
        });

        if (rows) {
            rows.addEventListener("click", function (event) {
                var row = event.target.closest(".nutrition-plan-row");
                if (!row) return;
                if (event.target.closest("[data-remove-row]")) {
                    row.remove();
                    setDirty();
                    updateMealCounts();
                    updateTotals();
                } else if (event.target.closest("[data-replace-food]")) {
                    openDialog(row);
                } else if (event.target.closest("[data-recalculate-macros]")) {
                    if (recalculateRow(row, true)) {
                        setDirty();
                        updateTotals();
                    }
                }
            });
            rows.addEventListener("input", function (event) {
                var target = event.target;
                var row = target.closest(".nutrition-plan-row");
                if (!row) return;
                if (target.matches('[data-macro]')) setMacroSource(row, "manual");
                if (target.matches('[name="item_name"]')) {
                    var foodId = row.querySelector('[name="item_food_id"]');
                    if (foodId) foodId.value = "";
                    updateRowMealChoices(row, null, false);
                    setMacroSource(row, "manual");
                }
                if (target.matches("[data-grams]")) {
                    var food = foodById.get(String((row.querySelector('[name="item_food_id"]') || {}).value || ""));
                    if (food) {
                        syncAmount(row, food);
                        if ((row.querySelector("[data-macros-source]") || {}).value === "auto") recalculateRow(row, false);
                    }
                }
                setDirty();
                updateTotals();
            });
            rows.addEventListener("change", function (event) {
                var row = event.target.closest(".nutrition-plan-row");
                if (!row) return;
                if (event.target.matches('[name="item_day_number"]')) {
                    var day = parseInt(event.target.value, 10) || 1;
                    var chip = row.querySelector(".nutrition-plan-day-chip");
                    if (chip) chip.textContent = "روز " + day;
                    row.setAttribute("data-day-row", String(day));
                    showDay(activeDay);
                } else if (event.target.matches('[name="item_meal"]')) {
                    var linkedFoodId = row.querySelector('[name="item_food_id"]');
                    var linkedFood = foodById.get(String(linkedFoodId && linkedFoodId.value));
                    if (updateRowMealChoices(row, linkedFood, true)) setDirty();
                    syncMealColor(row);
                    applyMealFilter();
                    updateMealCounts();
                    updateTotals();
                    setDirty();
                }
            });
        }

        function updateMealCounts() {
            if (!rows) return;
            var counts = { all: 0, breakfast: 0, lunch: 0, dinner: 0, snack: 0 };
            rows.querySelectorAll(".nutrition-plan-row").forEach(function (row) {
                var dayInput = row.querySelector('[name="item_day_number"]');
                var rowDay = parseInt(dayInput ? dayInput.value : row.getAttribute("data-day-row"), 10) || 1;
                if (rowDay !== activeDay) return;
                counts.all += 1;
                var mealSelect = row.querySelector('[name="item_meal"]');
                var group = groupForMeal(mealSelect && mealSelect.value);
                if (Object.prototype.hasOwnProperty.call(counts, group)) counts[group] += 1;
            });
            Object.keys(counts).forEach(function (key) {
                var badge = root.querySelector('[data-meal-count="' + key + '"]');
                if (badge) badge.textContent = String(counts[key]);
            });
        }

        function applyMealFilter() {
            if (!rows) return;
            rows.querySelectorAll(".nutrition-plan-row").forEach(function (row) {
                var mealSelect = row.querySelector('[name="item_meal"]');
                var group = groupForMeal(mealSelect && mealSelect.value);
                row.classList.toggle("is-meal-filtered", activeMealView !== "all" && activeMealView !== group);
            });
        }

        root.querySelectorAll("[data-meal-view]").forEach(function (button) {
            button.addEventListener("click", function () {
                activeMealView = button.getAttribute("data-meal-view") || "all";
                root.querySelectorAll("[data-meal-view]").forEach(function (item) {
                    var active = item === button;
                    item.classList.toggle("is-active", active);
                    item.setAttribute("aria-pressed", active ? "true" : "false");
                });
                applyMealFilter();
            });
        });

        root.querySelectorAll("[data-day-tab]").forEach(function (button) {
            button.addEventListener("click", function () { showDay(button.getAttribute("data-day-tab")); });
        });
        if (daySelect) daySelect.addEventListener("change", function () { showDay(daySelect.value); });
        var previousDay = root.querySelector("[data-day-previous]");
        var nextDay = root.querySelector("[data-day-next]");
        if (previousDay) previousDay.addEventListener("click", function () { showDay(activeDay - 1); });
        if (nextDay) nextDay.addEventListener("click", function () { showDay(activeDay + 1); });

        [
            ["[data-vegan-food-picker]", "[data-add-vegan-foods]"],
            ["[data-mediterranean-food-picker]", "[data-add-mediterranean-foods]"],
            ["[data-high-protein-food-picker]", "[data-add-high-protein-foods]"],
            ["[data-paleo-food-picker]", "[data-add-paleo-foods]"],
        ].forEach(function (pair) {
            var picker = root.querySelector(pair[0]);
            var addButton = root.querySelector(pair[1]);
            if (!picker || !addButton) return;
            addButton.addEventListener("click", function () {
                Array.from(picker.selectedOptions).forEach(function (option) {
                    var food = optionFood(option);
                    if (!food) return;
                    var meal = activeMealView !== "all" && foodMatchesMeal(food, activeMealView)
                        ? activeMealView
                        : (food.meal || "lunch");
                    var row = addRowFromTemplate(meal);
                    if (row) fillRowFromFood(row, food, meal);
                });
                setDirty();
                updateMealCounts();
                applyMealFilter();
                updateTotals();
            });
        });
        var addBlank = root.querySelector("[data-add-row]");
        if (addBlank) addBlank.addEventListener("click", function () {
            addRowFromTemplate(activeMealView === "all" ? "breakfast" : activeMealView);
            updateMealCounts();
            updateTotals();
        });

        if (form) {
            form.addEventListener("input", function (event) {
                if (!event.target.closest("[data-plan-rows]")) setDirty();
            });
            form.addEventListener("change", function (event) {
                if (!event.target.closest("[data-plan-rows]")) setDirty();
            });
            form.addEventListener("submit", function (event) {
                var submitter = event.submitter;
                if (submitter && actionInput) actionInput.value = submitter.getAttribute("data-action") || "save";
                if (currentDayInput) currentDayInput.value = String(activeDay);
                if (itemsJson) {
                    var payload = [];
                    rows.querySelectorAll(".nutrition-plan-row").forEach(function (row) {
                        var read = function (name) {
                            var input = row.querySelector('[name="' + name + '"]');
                            return input ? input.value : "";
                        };
                        if (!read("item_name").trim()) return;
                        payload.push({
                            food_id: read("item_food_id") || null,
                            name: read("item_name"),
                            amount: read("item_amount"),
                            grams: read("item_grams"),
                            day_number: read("item_day_number") || 1,
                            meal: read("item_meal") || "lunch",
                            meal_time: read("item_meal_time"),
                            calories_kcal: read("item_calories"),
                            protein_g: read("item_protein"),
                            carbs_g: read("item_carbs"),
                            fat_g: read("item_fat"),
                            fiber_g: read("item_fiber"),
                            sugar_alcohols_g: read("item_sugar_alcohols"),
                            note: read("item_note"),
                            macros_source: read("item_macros_source") || "manual"
                        });
                    });
                    itemsJson.value = JSON.stringify(payload);
                }
                submitting = true;
            });
        }

        window.addEventListener("beforeunload", function (event) {
            if (!dirty || submitting) return;
            event.preventDefault();
            event.returnValue = "";
        });

        if (dayTabs.length) showDay(activeDay);
        else showDay(1);
        rows.querySelectorAll(".nutrition-plan-row").forEach(function (row) {
            var foodId = row.querySelector('[name="item_food_id"]');
            updateRowMealChoices(row, foodById.get(String(foodId && foodId.value)), true);
            syncMealColor(row);
        });
        updateTotals();
        clearDirty();
    });
})();
