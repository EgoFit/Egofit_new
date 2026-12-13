(function (global) {
    "use strict";

    const GOAL_ORDER = [
        "any",
        "general",
        "performance",
        "body_composition",
        "strength",
        "hypertrophy",
        "endurance",
        "recovery"
    ];
    const UNSPECIFIED_GOAL = "__unspecified__";

    function escapeHtml(value) {
        return String(value == null ? "" : value).replace(/[&<>"']/g, function (character) {
            return {
                "&": "&amp;",
                "<": "&lt;",
                ">": "&gt;",
                '"': "&quot;",
                "'": "&#39;"
            }[character];
        });
    }

    function initialize(options) {
        const root = options.root;
        const input = options.input;
        const select = options.select;
        const addButton = options.addButton;
        const catalog = Array.isArray(options.catalog) ? options.catalog : [];
        const items = Array.isArray(options.items) ? options.items : [];
        const text = options.text || {};
        const setStatus = typeof options.setStatus === "function" ? options.setStatus : function () {};
        let activeGoal = "";
        let activePage = 0;

        function goalKey(item) {
            return String(item.goal || "").trim() || UNSPECIFIED_GOAL;
        }

        function goalOrder(key) {
            if (key === UNSPECIFIED_GOAL) return GOAL_ORDER.length + 1;
            const index = GOAL_ORDER.indexOf(key);
            return index === -1 ? GOAL_ORDER.length : index;
        }

        function groups() {
            const grouped = new Map();
            items.forEach(function (item, index) {
                const key = goalKey(item);
                if (!grouped.has(key)) {
                    grouped.set(key, {
                        key: key,
                        label: key === UNSPECIFIED_GOAL
                            ? (text.supplementGoalUnspecified || "Goal unspecified")
                            : (item.goal_label || item.goal || key),
                        entries: []
                    });
                }
                grouped.get(key).entries.push({item: item, index: index});
            });
            return Array.from(grouped.values()).sort(function (left, right) {
                const orderDifference = goalOrder(left.key) - goalOrder(right.key);
                return orderDifference || left.label.localeCompare(right.label);
            });
        }

        function metadata(item) {
            return [
                item.active_ingredient || item.category_label,
                item.use_family_label,
                item.ais_group_label,
                item.goal_label || (goalKey(item) === UNSPECIFIED_GOAL ? text.supplementGoalUnspecified : item.goal)
            ].filter(Boolean).map(escapeHtml).join(" · ");
        }

        function renderDetails(item) {
            const reviewReasons = Array.isArray(item.review_reasons) ? item.review_reasons : [];
            const content = [];
            if (item.rationale) {
                content.push("<p><strong>" + escapeHtml(text.supplementRationale) + ":</strong> " + escapeHtml(item.rationale) + "</p>");
            }
            if (item.safety_notes) {
                content.push('<p class="supplement-safety-note">' + escapeHtml(item.safety_notes) + "</p>");
            }
            if (item.contraindications) {
                content.push("<p><strong>" + escapeHtml(text.supplementContraindications) + ":</strong> " + escapeHtml(item.contraindications) + "</p>");
            }
            if (item.drug_interactions) {
                content.push("<p><strong>" + escapeHtml(text.supplementInteractions) + ":</strong> " + escapeHtml(item.drug_interactions) + "</p>");
            }
            if (reviewReasons.length) {
                content.push('<ul class="supplement-review-needed">' + reviewReasons.map(function (reason) {
                    return "<li>" + escapeHtml(reason) + "</li>";
                }).join("") + "</ul>");
            }
            if (item.duration) {
                content.push("<p><strong>" + escapeHtml(text.supplementDuration) + ":</strong> " + escapeHtml(item.duration) + "</p>");
            }
            if (item.monitoring_notes) {
                content.push("<p><strong>" + escapeHtml(text.supplementMonitoring) + ":</strong> " + escapeHtml(item.monitoring_notes) + "</p>");
            }
            return content.length
                ? '<details class="automatic-supplement-details"><summary>' + escapeHtml(text.supplementDetails) + '</summary><div class="automatic-supplement-details__body">' + content.join("") + "</div></details>"
                : "";
        }

        function renderCard(item, index) {
            const min = item.dose_min || "0.001";
            const max = item.dose_max || "999999";
            const reviewRequired = Boolean(item.review_required || (item.review_reasons || []).length);
            const doseUnit = item.rule_id
                ? '<label><span>' + escapeHtml(text.supplementDoseUnit) + '</span><input class="admin-input" value="' + escapeHtml(item.dose_unit_label || item.dose_unit || "") + '" readonly></label>'
                : '<label><span>' + escapeHtml(text.supplementDoseUnit) + '</span><select class="admin-input" data-supp-key="dose_unit">' + (item.dose_unit_options || []).map(function (option) {
                    return '<option value="' + escapeHtml(option[0]) + '"' + (String(item.dose_unit || "") === String(option[0]) ? " selected" : "") + ">" + escapeHtml(option[1]) + "</option>";
                }).join("") + "</select></label>";

            return '<article class="automatic-supplement-card" data-supplement-row="' + index + '">' +
                '<header><div><strong>' + escapeHtml(item.name) + '</strong><small>' + metadata(item) + '</small></div>' +
                '<button type="button" class="admin-secondary-btn admin-secondary-btn--small" data-supplement-remove>' + escapeHtml(text.remove) + '</button></header>' +
                '<div class="automatic-supplement-card__badges">' +
                '<span class="automatic-supplement-card__source">' + escapeHtml(item.source === "auto" ? text.supplementSourceAuto : text.supplementSourceManual) + '</span>' +
                (reviewRequired ? '<span class="automatic-supplement-review-badge" role="status">' + escapeHtml(text.supplementReviewRequired) + '</span>' : "") +
                '</div>' +
                renderDetails(item) +
                '<div class="supplement-fields-grid">' +
                '<label><span>' + escapeHtml(text.supplementDose) + '</span><input class="admin-input" type="number" min="' + escapeHtml(min) + '" max="' + escapeHtml(max) + '" step="0.001" value="' + escapeHtml(item.dose || "") + '" data-supp-key="dose" required></label>' +
                doseUnit +
                '<label><span>' + escapeHtml(text.supplementFrequency) + '</span><input class="admin-input" maxlength="120" value="' + escapeHtml(item.frequency || "") + '" data-supp-key="frequency" required></label>' +
                '<label><span>' + escapeHtml(text.supplementTiming) + '</span><input class="admin-input" maxlength="120" value="' + escapeHtml(item.timing || "") + '" data-supp-key="timing"></label>' +
                '</div>' +
                (reviewRequired ? '<label class="field-group automatic-supplement-review-note"><span>' + escapeHtml(text.supplementReviewNote) + '</span><textarea class="admin-input" rows="2" maxlength="2000" data-supp-key="review_note" required>' + escapeHtml(item.review_note || "") + '</textarea></label>' : "") +
                '<label class="automatic-supplement-confirm"><input type="checkbox" data-supp-key="confirmed"' + (item.confirmed === true ? " checked" : "") + '><span>' + escapeHtml(text.supplementConfirm) + '</span></label>' +
                '</article>';
        }

        function renderOptions() {
            if (!select) return;
            const previousValue = select.value;
            select.innerHTML = '<option value="">' + escapeHtml(text.supplementChoose) + "</option>" + catalog.map(function (item) {
                const optionDetails = [item.ais_group_label, item.goal_label].filter(Boolean).join(" · ");
                return '<option value="' + escapeHtml(item.supplement_id) + '">' + escapeHtml(item.name) + (optionDetails ? " · " + escapeHtml(optionDetails) : "") + "</option>";
            }).join("");
            if (catalog.some(function (item) { return String(item.supplement_id) === previousValue; })) {
                select.value = previousValue;
            }
        }

        function render() {
            if (!root) return;
            renderOptions();
            const availableGroups = groups();
            if (!availableGroups.length) {
                activeGoal = "";
                activePage = 0;
                root.innerHTML = '<p class="automatic-supplement-empty">' + escapeHtml(text.supplementEmpty) + "</p>";
                return;
            }

            let activeGroup = availableGroups.find(function (group) { return group.key === activeGoal; });
            if (!activeGroup) {
                activeGroup = availableGroups[0];
                activeGoal = activeGroup.key;
                activePage = 0;
            }
            activePage = Math.max(0, Math.min(activePage, activeGroup.entries.length - 1));
            const currentEntry = activeGroup.entries[activePage];
            const goalNavigation = '<nav class="automatic-supplement-goals" aria-label="' + escapeHtml(text.supplementGoalNavigation) + '">' + availableGroups.map(function (group) {
                return '<button type="button" class="automatic-supplement-goal" data-supplement-goal="' + escapeHtml(group.key) + '" aria-pressed="' + (group.key === activeGoal ? "true" : "false") + '"><span>' + escapeHtml(group.label) + '</span><span class="automatic-supplement-goal__count">' + group.entries.length + '</span></button>';
            }).join("") + "</nav>";
            const pageNavigation = '<nav class="automatic-supplement-pagination" aria-label="' + escapeHtml(text.supplementPageNavigation) + '">' +
                '<button type="button" class="admin-secondary-btn admin-secondary-btn--small" data-supplement-page="previous"' + (activePage === 0 ? " disabled" : "") + '>' + escapeHtml(text.supplementPrevious) + '</button>' +
                '<span class="automatic-supplement-pagination__status" data-supplement-page-status aria-live="polite">' + escapeHtml(text.supplementPage) + " " + (activePage + 1) + " / " + activeGroup.entries.length + " · " + escapeHtml(activeGroup.label) + "</span>" +
                '<button type="button" class="admin-secondary-btn admin-secondary-btn--small" data-supplement-page="next"' + (activePage >= activeGroup.entries.length - 1 ? " disabled" : "") + '>' + escapeHtml(text.supplementNext) + "</button></nav>";
            root.innerHTML = goalNavigation + pageNavigation + renderCard(currentEntry.item, currentEntry.index);
        }

        function collect() {
            if (!root) return items;
            const row = root.querySelector("[data-supplement-row]");
            if (row) {
                const index = Number(row.dataset.supplementRow);
                const item = items[index];
                if (item) {
                    row.querySelectorAll("[data-supp-key]").forEach(function (field) {
                        item[field.dataset.suppKey] = field.type === "checkbox" ? field.checked : field.value;
                    });
                }
            }
            if (input) input.value = JSON.stringify(items);
            return items;
        }

        function focusField(index, key) {
            const item = items[index];
            if (!item) return;
            collect();
            activeGoal = goalKey(item);
            const activeGroup = groups().find(function (group) { return group.key === activeGoal; });
            activePage = activeGroup ? activeGroup.entries.findIndex(function (entry) { return entry.index === index; }) : 0;
            render();
            const field = root && root.querySelector('[data-supplement-row="' + index + '"] [data-supp-key="' + key + '"]');
            if (field) {
                field.classList.add("is-invalid");
                field.setAttribute("aria-invalid", "true");
                field.focus();
                field.scrollIntoView({block: "center", behavior: "smooth"});
            }
        }

        if (root) {
            root.addEventListener("click", function (event) {
                const removeButton = event.target.closest("[data-supplement-remove]");
                if (removeButton) {
                    collect();
                    const row = removeButton.closest("[data-supplement-row]");
                    const index = Number(row && row.dataset.supplementRow);
                    if (Number.isInteger(index) && index >= 0 && index < items.length) items.splice(index, 1);
                    render();
                    collect();
                    return;
                }

                const goalButton = event.target.closest("[data-supplement-goal]");
                if (goalButton) {
                    collect();
                    activeGoal = goalButton.dataset.supplementGoal;
                    activePage = 0;
                    render();
                    return;
                }

                const pageButton = event.target.closest("[data-supplement-page]");
                if (pageButton && !pageButton.disabled) {
                    collect();
                    activePage += pageButton.dataset.supplementPage === "next" ? 1 : -1;
                    render();
                }
            });
            root.addEventListener("input", function (event) {
                if (event.target.matches("[data-supp-key]")) {
                    event.target.classList.remove("is-invalid");
                    event.target.removeAttribute("aria-invalid");
                }
                collect();
            });
            root.addEventListener("change", collect);
        }

        if (addButton && select) {
            addButton.addEventListener("click", function () {
                collect();
                const item = catalog.find(function (candidate) {
                    return String(candidate.supplement_id) === String(select.value);
                });
                if (!item) return;
                if (items.some(function (selected) { return Number(selected.supplement_id) === Number(item.supplement_id); })) {
                    setStatus(text.supplementDuplicate);
                    return;
                }
                items.push(Object.assign({}, item, {source: "manual", review_note: "", confirmed: false}));
                activeGoal = goalKey(item);
                const activeGroup = groups().find(function (group) { return group.key === activeGoal; });
                activePage = activeGroup ? activeGroup.entries.length - 1 : 0;
                select.value = "";
                render();
                collect();
            });
        }

        render();
        collect();
        return {items: items, collect: collect, focusField: focusField};
    }

    global.AutomaticProgramSupplementEditor = {initialize: initialize};
})(window);
