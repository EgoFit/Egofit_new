/* Coach/admin manual nutrition plan editor: dynamic rows, library fill and
   live macro totals. Uses progressive enhancement; server recalculates totals. */
(function () {
    "use strict";

    document.addEventListener("DOMContentLoaded", function () {
        var root = document.querySelector("[data-nutrition-plan-editor]");
        if (!root) {
            return;
        }
        var form = root.querySelector("[data-plan-form]");
        var rows = root.querySelector("[data-plan-rows]");
        var template = document.querySelector("[data-plan-row-template]");
        var picker = root.querySelector("[data-food-picker]");
        var veganPicker = root.querySelector("[data-vegan-food-picker]");
        var addVeganFoods = root.querySelector("[data-add-vegan-foods]");
        var mediterraneanPicker = root.querySelector("[data-mediterranean-food-picker]");
        var addMediterraneanFoods = root.querySelector("[data-add-mediterranean-foods]");
        var addFromLibrary = root.querySelector("[data-add-from-library]");
        var addRow = root.querySelector("[data-add-row]");
        var compare = root.querySelector("[data-plan-compare]");
        var actionInput = root.querySelector("[data-plan-action]");

        function addRowFromTemplate() {
            if (!template || !rows) {
                return null;
            }
            var node = template.content.firstElementChild.cloneNode(true);
            rows.appendChild(node);
            bindRow(node);
            updateTotals();
            return node;
        }

        function bindRow(row) {
            row.querySelectorAll("input, select").forEach(function (el) {
                el.addEventListener("input", updateTotals);
                el.addEventListener("change", updateTotals);
            });
            var remove = row.querySelector("[data-remove-row]");
            if (remove) {
                remove.addEventListener("click", function () {
                    row.remove();
                    updateTotals();
                });
            }
        }

        function numeric(row, macro) {
            var input = row.querySelector('[data-macro="' + macro + '"]');
            var value = input ? parseFloat(input.value) : 0;
            return isNaN(value) ? 0 : value;
        }

        function optionalNumeric(row, macro) {
            var input = row.querySelector('[data-macro="' + macro + '"]');
            if (!input || input.value.trim() === "") return null;
            var value = parseFloat(input.value);
            return isNaN(value) ? null : value;
        }

        function showValue(cell, value) {
            if (cell) cell.textContent = value === null ? "—" : (Math.round(value * 100) / 100).toString();
        }

        function updateTotals() {
            var totals = { calories: 0, protein: 0, carbs: 0, fat: 0, fiber: 0, sugarAlcohols: 0, netCarbs: 0 };
            var allFiberKnown = true;
            var allSugarAlcoholsKnown = true;
            var allNetCarbsKnown = true;
            rows.querySelectorAll(".nutrition-plan-row").forEach(function (row) {
                totals.calories += numeric(row, "calories");
                totals.protein += numeric(row, "protein");
                totals.carbs += numeric(row, "carbs");
                totals.fat += numeric(row, "fat");
                var fiber = optionalNumeric(row, "fiber");
                var sugarAlcohols = optionalNumeric(row, "sugar-alcohols");
                if (fiber === null) allFiberKnown = false;
                else totals.fiber += fiber;
                if (sugarAlcohols === null) allSugarAlcoholsKnown = false;
                else totals.sugarAlcohols += sugarAlcohols;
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
                if (cell) {
                    cell.textContent = Math.round(totals[key] * 10) / 10;
                }
            });
            showValue(root.querySelector("[data-total-fiber]"), allFiberKnown ? totals.fiber : null);
            showValue(root.querySelector("[data-total-sugar-alcohols]"), allSugarAlcoholsKnown ? totals.sugarAlcohols : null);
            showValue(root.querySelector("[data-total-net-carbs]"), allNetCarbsKnown ? totals.netCarbs : null);
            if (compare) {
                var target = compare.getAttribute("data-target-calories");
                if (target) {
                    var diff = Math.round(totals.calories - parseFloat(target));
                    compare.textContent = diff === 0
                        ? compare.getAttribute("data-match-label") || ""
                        : (diff > 0 ? "+" : "") + diff + " kcal";
                }
            }
        }

        if (addRow) {
            addRow.addEventListener("click", addRowFromTemplate);
        }

        if (addFromLibrary) {
            addFromLibrary.addEventListener("click", function () {
                if (!picker || !picker.value) {
                    return;
                }
                var option = picker.options[picker.selectedIndex];
                var row = addRowFromTemplate();
                if (!row) {
                    return;
                }
                fillRowFromFood(row, option);
                updateTotals();
            });
        }

        function fillRowFromFood(row, option) {
            row.querySelector('[name="item_food_id"]').value = option.value;
            row.querySelector('[name="item_name"]').value = option.getAttribute("data-name") || option.textContent;
            row.querySelector('[name="item_amount"]').value = option.getAttribute("data-amount") || "";
            row.querySelector('[name="item_calories"]').value = option.getAttribute("data-calories") || "0";
            row.querySelector('[name="item_protein"]').value = option.getAttribute("data-protein") || "0";
            row.querySelector('[name="item_carbs"]').value = option.getAttribute("data-carbs") || "0";
            row.querySelector('[name="item_fiber"]').value = option.getAttribute("data-fiber") || "";
            row.querySelector('[name="item_sugar_alcohols"]').value = option.getAttribute("data-sugar-alcohols") || "";
            row.querySelector('[name="item_fat"]').value = option.getAttribute("data-fat") || "0";
            var meal = option.getAttribute("data-meal");
            if (meal) {
                var mealSelect = row.querySelector('[name="item_meal"]');
                if (mealSelect) mealSelect.value = meal;
            }
        }

        function addSelectedFoods(select) {
            if (!select) return;
            Array.from(select.selectedOptions).forEach(function (option) {
                    var row = addRowFromTemplate();
                    if (row) fillRowFromFood(row, option);
            });
            updateTotals();
        }

        if (addVeganFoods) {
            addVeganFoods.addEventListener("click", function () {
                addSelectedFoods(veganPicker);
            });
        }
        if (addMediterraneanFoods) {
            addMediterraneanFoods.addEventListener("click", function () {
                addSelectedFoods(mediterraneanPicker);
            });
        }

        form.addEventListener("submit", function (event) {
            var submitter = event.submitter;
            if (submitter && actionInput) {
                actionInput.value = submitter.getAttribute("data-action") || "save";
            }
        });

        rows.querySelectorAll(".nutrition-plan-row").forEach(bindRow);
        updateTotals();
    });
})();
