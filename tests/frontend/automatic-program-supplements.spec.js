const { test, expect } = require("@playwright/test");
const fs = require("fs");
const path = require("path");

const projectRoot = path.resolve(__dirname, "../..");

const TEXT = {
  remove: "حذف",
  supplementChoose: "انتخاب مکمل",
  supplementEmpty: "مکملی به پیش‌نویس اضافه نشده است.",
  supplementGoalUnspecified: "هدف مشخص‌نشده",
  supplementGoalNavigation: "دسته‌بندی مکمل‌ها بر اساس هدف",
  supplementPageNavigation: "صفحه‌بندی مکمل‌ها",
  supplementPage: "صفحه",
  supplementPrevious: "مکمل قبلی",
  supplementNext: "مکمل بعدی",
  supplementDetails: "توضیحات و نکات ایمنی",
  supplementReviewRequired: "نیازمند بازبینی انسانی",
  supplementDuplicate: "این مکمل از قبل در برنامه وجود دارد.",
  supplementSourceAuto: "پیشنهاد خودکار",
  supplementSourceManual: "افزوده‌شده از کتابخانه",
  supplementRationale: "دلیل پیشنهاد",
  supplementContraindications: "موارد منع مصرف",
  supplementInteractions: "تداخل دارویی",
  supplementDuration: "مدت مصرف یا زمان بازبینی",
  supplementMonitoring: "پایش",
  supplementDose: "مقدار",
  supplementDoseUnit: "واحد",
  supplementFrequency: "دفعات مصرف",
  supplementTiming: "زمان مصرف",
  supplementReviewNote: "یادداشت بازبینی انسانی",
  supplementConfirm: "افزودن این مکمل را بررسی و تأیید می‌کنم."
};

function catalogItem(overrides) {
  return Object.assign({
    rule_id: null,
    supplement_id: 1,
    name: "مکمل",
    active_ingredient: "ماده مؤثره",
    category_label: "عملکرد ورزشی",
    use_family_label: "مکمل عملکردی",
    ais_group_label: "گروه A",
    goal: "performance",
    goal_label: "عملکرد ورزشی",
    dose: "5",
    dose_min: "0.001",
    dose_max: "999999",
    dose_unit: "g",
    dose_unit_label: "گرم",
    dose_unit_options: [["g", "گرم"], ["serving", "وعده مصرف"]],
    frequency: "روزانه",
    timing: "پس از تمرین",
    rationale: "دلیل پیشنهادی مکمل",
    safety_notes: "نکته ایمنی مکمل",
    contraindications: "موارد منع مصرف مکمل",
    drug_interactions: "تداخل دارویی مکمل",
    duration: "هشت هفته",
    monitoring_notes: "پایش دوره‌ای",
    review_reasons: [],
    review_required: false,
    source: "auto",
    confirmed: true
  }, overrides || {});
}

async function mountEditor(page) {
  const items = [
    catalogItem({supplement_id: 1, name: "کراتین", goal: "performance", goal_label: "عملکرد ورزشی", dose: "5"}),
    catalogItem({supplement_id: 2, name: "کافئین", goal: "performance", goal_label: "عملکرد ورزشی", dose: "200"}),
    catalogItem({supplement_id: 3, name: "ویتامین", goal: "general", goal_label: "سلامت عمومی", dose: "1"}),
    catalogItem({supplement_id: 4, name: "مکمل بدون هدف", goal: "", goal_label: "", dose: "2", review_required: true, review_reasons: ["بازبینی انسانی لازم است."], review_note: ""}),
    catalogItem({supplement_id: 5, name: "مکمل همه هدف‌ها", goal: "any", goal_label: "همه اهداف", dose: "3"})
  ];
  const catalog = items.concat([
    catalogItem({supplement_id: 6, name: "مکمل ریکاوری", goal: "recovery", goal_label: "ریکاوری", dose: "", rule_id: null, source: "manual", confirmed: false})
  ]);

  await page.setContent(`
    <body dir="rtl">
      <section class="automatic-supplements">
        <select id="automatic-supplement-rule"></select>
        <button type="button" id="automatic-supplement-add">افزودن</button>
        <input type="hidden" id="supplements-json">
        <div id="automatic-supplement-editor" class="automatic-supplement-list" aria-live="polite"></div>
      </section>
    </body>
  `);
  await page.addStyleTag({
    content: fs.readFileSync(path.join(projectRoot, "assets/css/automatic-programming.css"), "utf8")
  });
  await page.addStyleTag({content: "html, body { margin: 0; }"});
  await page.addScriptTag({
    content: fs.readFileSync(path.join(projectRoot, "assets/js/automatic-program-supplements.js"), "utf8")
  });
  await page.evaluate(({catalogData, selectedData, labels}) => {
    window.__supplementEditor = window.AutomaticProgramSupplementEditor.initialize({
      root: document.getElementById("automatic-supplement-editor"),
      input: document.getElementById("supplements-json"),
      select: document.getElementById("automatic-supplement-rule"),
      addButton: document.getElementById("automatic-supplement-add"),
      catalog: catalogData,
      items: selectedData,
      text: labels
    });
  }, {catalogData: catalog, selectedData: items, labels: TEXT});
}

test("supplement goal pages preserve edits and keep details closed by default", async ({ page }) => {
  await mountEditor(page);

  const goalButtons = page.locator("[data-supplement-goal]");
  await expect(goalButtons).toHaveCount(4);
  expect(await goalButtons.evaluateAll((buttons) => buttons.map((button) => button.dataset.supplementGoal))).toEqual([
    "any", "general", "performance", "__unspecified__"
  ]);
  await expect(goalButtons.first()).toHaveAttribute("aria-pressed", "true");

  await page.locator('[data-supplement-goal="performance"]').click();
  await expect(page.locator("[data-supplement-row] > header strong")).toHaveText("کراتین");
  const details = page.locator(".automatic-supplement-details");
  await expect(details).not.toHaveAttribute("open", "");
  await details.locator("summary").click();
  await expect(details).toHaveAttribute("open", "");

  await page.locator('[data-supp-key="dose"]').fill("6.5");
  await page.getByRole("button", {name: "مکمل بعدی"}).click();
  await expect(page.locator("[data-supplement-row] > header strong")).toHaveText("کافئین");
  await page.getByRole("button", {name: "مکمل قبلی"}).click();
  await expect(page.locator('[data-supp-key="dose"]')).toHaveValue("6.5");

  await page.locator('[data-supplement-goal="__unspecified__"]').click();
  await page.evaluate(() => window.__supplementEditor.focusField(3, "review_note"));
  await expect(page.locator('[data-supp-key="review_note"]')).toBeFocused();
  await page.locator('[data-supp-key="review_note"]').fill("پس از بررسی ایمنی تأیید شد.");

  const savedItems = await page.evaluate(() => JSON.parse(document.getElementById("supplements-json").value));
  expect(savedItems).toHaveLength(5);
  expect(savedItems[0].dose).toBe("6.5");
  expect(savedItems[3].review_note).toBe("پس از بررسی ایمنی تأیید شد.");
  expect(savedItems[4].confirmed).toBe(true);
});

test("adding and removing a supplement activates and clears its goal category", async ({ page }) => {
  await mountEditor(page);
  await page.locator("#automatic-supplement-rule").selectOption("6");
  await page.locator("#automatic-supplement-add").click();

  await expect(page.locator('[data-supplement-goal="recovery"]')).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("[data-supplement-row] > header strong")).toHaveText("مکمل ریکاوری");
  let savedItems = await page.evaluate(() => JSON.parse(document.getElementById("supplements-json").value));
  expect(savedItems).toHaveLength(6);
  expect(savedItems[5].source).toBe("manual");

  await page.locator("[data-supplement-remove]").click();
  await expect(page.locator('[data-supplement-goal="recovery"]')).toHaveCount(0);
  savedItems = await page.evaluate(() => JSON.parse(document.getElementById("supplements-json").value));
  expect(savedItems).toHaveLength(5);
});

test("supplement controls stay within the viewport on narrow RTL screens", async ({ page }) => {
  await mountEditor(page);

  for (const width of [320, 390, 768, 1280]) {
    await page.setViewportSize({width, height: 900});
    const pageWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(pageWidth).toBeLessThanOrEqual(width + 1);
  }
});
