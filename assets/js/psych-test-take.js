(function () {
    "use strict";

    function initQuiz(form) {
        var questions = Array.prototype.slice.call(form.querySelectorAll("[data-quiz-question]"));
        if (!questions.length) return;

        var controls = form.querySelector("[data-quiz-controls]");
        var fallback = form.querySelector("[data-quiz-fallback]");
        var back = form.querySelector("[data-quiz-back]");
        var next = form.querySelector("[data-quiz-next]");
        var submit = form.querySelector("[data-quiz-submit]");
        var currentLabel = document.querySelector("[data-quiz-current]");
        var progressBar = document.querySelector("[data-quiz-progressbar]");
        var progressFill = document.querySelector("[data-quiz-progress-fill]");
        var hint = form.querySelector("[data-quiz-hint]");
        var current = 0;

        function selected(index) {
            return questions[index].querySelector('input[type="radio"]:checked');
        }

        function showQuestion(index) {
            current = Math.max(0, Math.min(index, questions.length - 1));
            questions.forEach(function (question, questionIndex) {
                question.hidden = questionIndex !== current;
                question.classList.toggle("is-active", questionIndex === current);
            });
            back.disabled = current === 0;
            next.hidden = current === questions.length - 1;
            submit.hidden = current !== questions.length - 1;
            if (hint) hint.textContent = "";
            if (currentLabel) currentLabel.textContent = String(current + 1);
            if (progressBar) progressBar.setAttribute("aria-valuenow", String(current + 1));
            if (progressFill) progressFill.style.width = ((current + 1) / questions.length * 100) + "%";
            document.querySelectorAll("[data-quiz-step]").forEach(function (step) {
                var stepIndex = Number(step.getAttribute("data-quiz-step"));
                step.classList.toggle("is-active", stepIndex === current);
                step.classList.toggle("is-done", stepIndex < current);
            });
        }

        function advance() {
            if (!selected(current)) {
                questions[current].classList.add("needs-answer");
                if (hint) hint.textContent = "لطفاً یک گزینه را انتخاب کنید.";
                questions[current].querySelector('input[type="radio"]').focus();
                return;
            }
            showQuestion(current + 1);
            questions[current].querySelector("legend").setAttribute("tabindex", "-1");
            questions[current].querySelector("legend").focus({ preventScroll: true });
        }

        form.addEventListener("change", function (event) {
            if (event.target.matches('input[type="radio"]')) {
                event.target.closest("[data-quiz-question]").classList.remove("needs-answer");
                if (hint) hint.textContent = "";
            }
        });
        next.addEventListener("click", advance);
        back.addEventListener("click", function () { showQuestion(current - 1); });
        form.addEventListener("submit", function (event) {
            var missing = questions.findIndex(function (_question, index) { return !selected(index); });
            if (missing !== -1) {
                event.preventDefault();
                showQuestion(missing);
                questions[missing].classList.add("needs-answer");
                if (hint) hint.textContent = "لطفاً به این سؤال پاسخ دهید.";
                questions[missing].querySelector('input[type="radio"]').focus();
            }
        });

        var storedAnswers = document.getElementById("psych-submitted-answers");
        if (storedAnswers) {
            try {
                var answers = JSON.parse(storedAnswers.textContent || "[]");
                answers.forEach(function (value, index) {
                    if (questions[index]) {
                        var input = Array.prototype.slice.call(questions[index].querySelectorAll('input[type="radio"]')).find(function (option) {
                            return option.value === String(value);
                        });
                        if (input) input.checked = true;
                    }
                });
            } catch (_error) {
                // Ignore malformed prior form state and keep the quiz usable.
            }
        }

        form.classList.add("is-wizard");
        if (controls) controls.hidden = false;
        if (fallback) fallback.hidden = true;
        showQuestion(0);
    }

    document.addEventListener("DOMContentLoaded", function () {
        document.querySelectorAll("[data-psych-quiz]").forEach(initQuiz);
    });
}());
