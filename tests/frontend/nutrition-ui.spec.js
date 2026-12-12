const { test, expect } = require("@playwright/test");
const fs = require("fs");
const path = require("path");

const projectRoot = path.resolve(__dirname, "../..");

async function addStyles(page, files) {
  for (const file of files) {
    await page.addStyleTag({
      content: fs.readFileSync(path.join(projectRoot, file), "utf8"),
    });
  }
}

const STYLES = ["assets/css/tokens.css", "assets/css/app.css", "assets/css/nutrition.css", "assets/css/nutrition-planner.css"];

test("somatotype CTA is a modern 44px button without layout overflow", async ({ page }) => {
  await page.setContent(`
    <body>
      <section class="somatotype-hero">
        <div class="somatotype-hero__head">
          <div class="somatotype-hero__intro"><h3>سوماتوتیپ</h3><p>توضیح</p></div>
          <a class="somatotype-cta" href="#">تنظیم ترجیحات غذایی</a>
        </div>
      </section>
    </body>
  `);
  await addStyles(page, STYLES);

  for (const width of [320, 440, 760, 970]) {
    await page.setViewportSize({ width, height: 800 });
    const metrics = await page.evaluate(() => {
      const cta = document.querySelector(".somatotype-cta");
      const style = getComputedStyle(cta);
      return {
        height: cta.getBoundingClientRect().height,
        radius: parseFloat(style.borderTopLeftRadius),
        gradient: style.backgroundImage.includes("gradient"),
        overflow: document.documentElement.scrollWidth - window.innerWidth,
      };
    });
    expect(metrics.height).toBeGreaterThanOrEqual(44);
    expect(metrics.radius).toBeGreaterThanOrEqual(12);
    expect(metrics.gradient).toBeTruthy();
    expect(metrics.overflow).toBeLessThanOrEqual(1);
  }
});

test("nutrition preferences layout is responsive and never overflows", async ({ page }) => {
  await page.setContent(`
    <body>
      <section class="nutrition-preferences">
        <header class="nutrition-preferences__header"><h1>ترجیحات غذایی</h1></header>
        <div class="nutrition-preferences__layout">
          <form class="nutrition-form">
            <section class="nutrition-card">
              <div class="nutrition-goal-grid">
                <label class="nutrition-goal-card"><input type="radio" name="g"><span class="nutrition-goal-card__body"><strong>کاهش</strong></span></label>
                <label class="nutrition-goal-card"><input type="radio" name="g"><span class="nutrition-goal-card__body"><strong>حفظ</strong></span></label>
                <label class="nutrition-goal-card"><input type="radio" name="g"><span class="nutrition-goal-card__body"><strong>افزایش</strong></span></label>
                <label class="nutrition-goal-card"><input type="radio" name="g"><span class="nutrition-goal-card__body"><strong>نامشخص</strong></span></label>
              </div>
            </section>
            <section class="nutrition-card"><div class="nutrition-grid-3"><div class="field-group"><input></div><div class="field-group"><input></div><div class="field-group"><input></div></div></section>
          </form>
          <aside class="nutrition-preview"><h2>پیش‌نمایش</h2><div class="nutrition-preview__stat"><strong>2000</strong></div></aside>
        </div>
      </section>
    </body>
  `);
  await addStyles(page, STYLES);

  for (const width of [320, 440, 760, 970]) {
    await page.setViewportSize({ width, height: 900 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth
    );
    expect(overflow).toBeLessThanOrEqual(1);
  }

  await page.setViewportSize({ width: 970, height: 900 });
  const columns = await page.evaluate(
    () => getComputedStyle(document.querySelector(".nutrition-preferences__layout")).gridTemplateColumns.split(" ").length
  );
  expect(columns).toBe(2);
});

test("automatic nutrition preview caps calories at TDEE and recalculates event budgets", async ({ page }) => {
  await page.setContent(`
    <body>
      <div class="nutrition-target-strip" data-tdee="2000" data-requested-calories="2000" data-effective-calories="2000">
        <strong data-live-requested-calories>2000</strong>
        <strong data-live-calories>2000</strong>
        <strong data-live-main-allocation>—</strong>
        <strong data-live-snack-allocation>—</strong>
        <strong data-live-snack-count>—</strong>
      </div>
      <form class="nutrition-planner-settings-form" data-inherited-goal="maintain">
        <select name="energy_goal"><option value="" selected>پیشنهاد</option><option value="loss">کاهش</option></select>
        <select name="calorie_adjustment"><option value="" selected>پیشنهاد</option><option value="plus_500">افزایش ۵۰۰</option></select>
        <select name="meals_per_day"><option value="3" selected>۳</option><option value="2">۲</option></select>
        <select name="snacks_per_day"><option value="1" selected>۱</option><option value="0">۰</option></select>
        <select name="training_time"><option value="none" selected>بدون تمرین</option><option value="morning">صبح</option></select>
      </form>
    </body>
  `);
  await page.addScriptTag({ path: path.join(projectRoot, "assets/js/nutrition-planner.js") });
  await page.evaluate(() => document.dispatchEvent(new Event("DOMContentLoaded")));

  await page.locator('[name="energy_goal"]').selectOption("loss");
  expect(await page.locator("[data-live-requested-calories]").textContent()).toBe("1500");
  expect(await page.locator("[data-live-calories]").textContent()).toBe("1500");
  expect(await page.locator("[data-live-main-allocation]").textContent()).toBe("464");
  expect(await page.locator("[data-live-snack-allocation]").textContent()).toBe("105");

  await page.locator('[name="calorie_adjustment"]').selectOption("plus_500");
  expect(await page.locator("[data-live-requested-calories]").textContent()).toBe("2500");
  expect(await page.locator("[data-live-calories]").textContent()).toBe("2000");
  expect(await page.locator("[data-live-main-allocation]").textContent()).toBe("620");
  expect(await page.locator("[data-live-snack-allocation]").textContent()).toBe("139");

  await page.locator('[name="snacks_per_day"]').selectOption("0");
  expect(await page.locator("[data-live-snack-allocation]").textContent()).toBe("—");
  expect(await page.locator("[data-live-main-allocation]").textContent()).toBe("666");

  await page.locator('[name="training_time"]').selectOption("morning");
  await page.locator('[name="snacks_per_day"]').selectOption("1");
  expect(await page.locator("[data-live-snack-count]").textContent()).toBe("2");
  expect(await page.locator("[data-live-main-allocation]").textContent()).toBe("579");
  expect(await page.locator("[data-live-snack-allocation]").textContent()).toBe("130");
});

test("nutrition targets and health-review acknowledgement fit phone, tablet and desktop screens", async ({ page }) => {
  await page.setContent(`
    <body class="admin-dashboard nutrition-planner-page" dir="rtl">
      <main class="admin-app"><section class="admin-app__content">
        <section class="nutrition-planner">
          <div class="nutrition-target-strip">
            <span>سقف کالری <strong>۱۸۰۰</strong></span>
            <span>پروتئین <strong>۱۴۰ گرم</strong></span>
            <span class="nutrition-target-protein-rate">مبنای پروتئین: <strong>۲ گرم به‌ازای هر کیلوگرم</strong> · بازهٔ مجاز ۷۰–۲۳۱ گرم در روز</span>
            <div class="nutrition-target-allocation"><span>هر وعدهٔ اصلی <strong>۵۰۰</strong></span><span>هر میان‌وعده <strong>۱۱۲</strong></span></div>
          </div>
          <div class="nutrition-medical-review" role="alert">
            <strong>بازبینی سلامت لازم است</strong>
            <p>پروندهٔ سلامت فعال است. انتشار تا تأیید صریح مسئول برنامه قفل می‌ماند.</p>
            <label><input type="checkbox"><span>پروندهٔ سلامت را بررسی کردم و انتشار همین برنامه را تأیید می‌کنم.</span></label>
          </div>
        </section>
      </section></main>
    </body>
  `);
  await addStyles(page, STYLES);

  const viewports = [
    [320, 740], [375, 812], [440, 850], [560, 900], [760, 1024],
    [970, 900], [1024, 768], [1280, 900], [1440, 1000],
    [768, 1024], [1024, 768],
  ];
  for (const [width, height] of viewports) {
    await page.setViewportSize({ width, height });
    const metrics = await page.evaluate(() => {
      const content = document.querySelector(".admin-app__content").getBoundingClientRect();
      const review = document.querySelector(".nutrition-medical-review").getBoundingClientRect();
      const strip = document.querySelector(".nutrition-target-strip").getBoundingClientRect();
      return {
        pageOverflow: document.documentElement.scrollWidth - window.innerWidth,
        reviewInside: review.left >= content.left - 1 && review.right <= content.right + 1,
        stripInside: strip.left >= content.left - 1 && strip.right <= content.right + 1,
        checkboxVisible: document.querySelector(".nutrition-medical-review input").getBoundingClientRect().width >= 12,
      };
    });
    expect(metrics.pageOverflow, `${width}x${height} page overflow`).toBeLessThanOrEqual(1);
    expect(metrics.reviewInside, `${width}x${height} review overflow`).toBeTruthy();
    expect(metrics.stripInside, `${width}x${height} target overflow`).toBeTruthy();
    expect(metrics.checkboxVisible).toBeTruthy();
  }
});

test("structured exclusions and cuisine choices stay readable across screen widths", async ({ page }) => {
  await page.setContent(`
    <body>
      <section class="nutrition-card">
        <div class="nutrition-chip-grid">
          <ul>
            <li><label><input type="checkbox" checked><span>بدون لبنیات</span></label></li>
            <li><label><input type="checkbox"><span>بدون گلوتن</span></label></li>
            <li><label><input type="checkbox"><span>مرغ و پرندگان</span></label></li>
            <li><label><input type="checkbox"><span>آشپزی مدیترانه‌ای</span></label></li>
            <li><label><input type="checkbox"><span>غذاهای ایرانی با توضیح طولانی برای بررسی شکستن متن در عرض کم</span></label></li>
          </ul>
        </div>
      </section>
    </body>
  `);
  await addStyles(page, STYLES);

  for (const width of [320, 375, 440, 760, 970, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.mouse.move(width - 4, 796);
    const metrics = await page.evaluate(() => {
      const grid = document.querySelector(".nutrition-chip-grid ul");
      const chips = [...grid.querySelectorAll("label")];
      const gridRect = grid.getBoundingClientRect();
      return {
        pageOverflow: document.documentElement.scrollWidth - window.innerWidth,
        gridOverflow: grid.scrollWidth - grid.clientWidth,
        chipsInsideGrid: chips.every((chip) => {
          const rect = chip.getBoundingClientRect();
          return rect.left >= gridRect.left - 1 && rect.right <= gridRect.right + 1;
        }),
        selectedBorder: getComputedStyle(chips[0]).borderTopColor,
        selectedBackground: getComputedStyle(chips[0]).backgroundColor,
        unselectedBorder: getComputedStyle(chips[1]).borderTopColor,
        unselectedBackground: getComputedStyle(chips[1]).backgroundColor,
      };
    });
    expect(metrics.pageOverflow).toBeLessThanOrEqual(1);
    expect(metrics.gridOverflow).toBeLessThanOrEqual(1);
    expect(metrics.chipsInsideGrid).toBeTruthy();
    expect(metrics.selectedBorder).not.toBe(metrics.unselectedBorder);
    expect(metrics.selectedBackground).not.toBe(metrics.unselectedBackground);
  }
});

test("nutrition plan editor switches from readable cards to an internally scrolling table", async ({ page }) => {
  await page.setContent(`
    <body class="admin-dashboard nutrition-planner-page">
      <main class="admin-app">
        <div class="admin-app__layout">
          <aside class="admin-app__sidebar"></aside>
          <section class="admin-app__content">
            <section class="nutrition-plan-editor nutrition-planner" style="--planner-accent:#3454d1">
              <div class="nutrition-plan-table-wrap">
                <table class="nutrition-plan-table">
                  <thead><tr><th class="planner-day-cell">روز</th><th>غذا</th><th>مقدار</th><th>وعده</th><th>ساعت</th><th>کالری</th><th>پروتئین</th><th>کربو</th><th>چربی</th><th>فیبر</th><th>الکل قندی</th><th>کربوهیدرات خالص</th><th>یادداشت</th><th></th></tr></thead>
                  <tbody><tr class="nutrition-plan-row"><td class="planner-day-cell" data-field="day" data-label="روز"><span class="nutrition-plan-day-chip">روز ۱</span></td><td data-field="food" data-label="غذا"><input></td><td data-field="amount" data-label="مقدار و گرم"><input><input></td><td data-field="meal" data-label="وعده"><select><option>ناهار</option></select></td><td data-field="time" data-label="ساعت"><input></td><td data-field="calories" data-label="کالری"><input></td><td data-field="protein" data-label="پروتئین"><input></td><td data-field="carbs" data-label="کربوهیدرات"><input></td><td data-field="fat" data-label="چربی"><input></td><td data-field="sugar" data-label="الکل قندی"><input></td><td data-field="fiber" data-label="فیبر"><input></td><td data-field="net" data-label="کربوهیدرات خالص">—</td><td data-field="note" data-label="یادداشت"><input></td><td data-field="actions" data-label="عملیات"><button>×</button></td></tr></tbody>
                </table>
              </div>
              <button class="nutrition-planner-floating-add">افزودن غذا</button>
            </section>
          </section>
        </div>
      </main>
      <nav class="mobile-nav" style="position:fixed;bottom:0;height:72px;width:100%"></nav>
    </body>
  `);
  await addStyles(page, STYLES);
  await addStyles(page, [
    "assets/css/account.css",
    "assets/css/admin-portal.css",
    "assets/css/dashboard-polish.css",
    "assets/css/account-mobile.css",
    "assets/css/admin-portal-theme.css",
    "assets/css/coach-portal.css",
    "assets/css/nutrition-planner.css",
  ]);

  for (const width of [320, 375, 440, 480, 559, 560, 600, 760, 900, 970, 1024, 1280, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const metrics = await page.evaluate((width) => {
      const table = document.querySelector(".nutrition-plan-table");
      const row = document.querySelector(".nutrition-plan-row");
      const wrap = document.querySelector(".nutrition-plan-table-wrap");
      const editor = document.querySelector(".nutrition-plan-editor");
      const content = document.querySelector(".admin-app__content");
      const savebar = document.createElement("div");
      savebar.className = "nutrition-savebar";
      savebar.innerHTML = "<div class='nutrition-savebar__actions'><button class='nutrition-btn'>ذخیره</button><button class='nutrition-btn'>انتشار</button></div>";
      editor.append(savebar);
      const nav = document.querySelector(".mobile-nav");
      const saveRect = savebar.getBoundingClientRect();
      const navRect = nav.getBoundingClientRect();
      const floatingRect = document.querySelector(".nutrition-planner-floating-add").getBoundingClientRect();
      const contentRect = content.getBoundingClientRect();
      const editorRect = editor.getBoundingClientRect();
      const rowRect = row.getBoundingClientRect();
      return {
        overflow: document.documentElement.scrollWidth - window.innerWidth,
        rowDisplay: getComputedStyle(row).display,
        tableMinWidth: parseFloat(getComputedStyle(table).minWidth) || 0,
        wrapOverflow: getComputedStyle(wrap).overflowX,
        hasInternalTableScroll: wrap.scrollWidth > wrap.clientWidth + 1,
        editorInsideContent: editorRect.left >= contentRect.left - 1 && editorRect.right <= contentRect.right + 1,
        rowInsideEditor: width >= 970 || (rowRect.left >= editorRect.left - 1 && rowRect.right <= editorRect.right + 1),
        cardLabelsVisible: Array.from(row.querySelectorAll("td[data-label]")).every((cell) => getComputedStyle(cell, "::before").content !== "none"),
        savebarOverlapsNav: savebar.getBoundingClientRect().bottom > navRect.top && window.innerWidth < 760,
        floatingButtonClear: window.innerWidth >= 760 || floatingRect.bottom <= saveRect.top,
        savebarTop: saveRect.top,
      };
    }, width);
    expect(metrics.overflow).toBeLessThanOrEqual(1);
    expect(metrics.editorInsideContent).toBeTruthy();
    expect(metrics.rowInsideEditor).toBeTruthy();
    if (width < 970) {
      expect(metrics.rowDisplay).toBe("grid");
      expect(metrics.cardLabelsVisible).toBeTruthy();
    } else {
      expect(metrics.rowDisplay).toBe("table-row");
      expect(metrics.wrapOverflow).toBe("auto");
      expect(metrics.hasInternalTableScroll).toBeTruthy();
    }
    if (width < 760) expect(metrics.savebarOverlapsNav).toBeFalsy();
    if (width < 760) expect(metrics.floatingButtonClear).toBeTruthy();
  }

  await page.evaluate(() => {
    document.body.className = "coach-portal-dashboard nutrition-planner-page";
    document.querySelector(".admin-app").className = "coach-app";
    document.querySelector(".admin-app__layout").className = "coach-app__layout";
    document.querySelector(".admin-app__sidebar").className = "coach-app__sidebar";
    document.querySelector(".admin-app__content").className = "coach-app__content";
  });
  for (const width of [320, 375, 440, 480, 559, 560, 600, 760, 900, 970, 1024, 1280, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const metrics = await page.evaluate((width) => {
      const row = document.querySelector(".nutrition-plan-row");
      const wrap = document.querySelector(".nutrition-plan-table-wrap");
      const editor = document.querySelector(".nutrition-plan-editor");
      const content = document.querySelector(".coach-app__content");
      const rowRect = row.getBoundingClientRect();
      const editorRect = editor.getBoundingClientRect();
      const contentRect = content.getBoundingClientRect();
      const controls = [...row.querySelectorAll("input, select")].filter((control) => control.getClientRects().length);
      return {
        overflow: document.documentElement.scrollWidth - window.innerWidth,
        rowDisplay: getComputedStyle(row).display,
        wrapOverflow: getComputedStyle(wrap).overflowX,
        hasInternalTableScroll: wrap.scrollWidth > wrap.clientWidth + 1,
        editorInsideContent: editorRect.left >= contentRect.left - 1 && editorRect.right <= contentRect.right + 1,
        rowInsideEditor: width >= 970 || (rowRect.left >= editorRect.left - 1 && rowRect.right <= editorRect.right + 1),
        controlsInsideRow: controls.every((control) => {
          const rect = control.getBoundingClientRect();
          return rect.left >= rowRect.left - 1 && rect.right <= rowRect.right + 1;
        }),
      };
    }, width);
    expect(metrics.overflow).toBeLessThanOrEqual(1);
    expect(metrics.editorInsideContent).toBeTruthy();
    expect(metrics.rowInsideEditor).toBeTruthy();
    expect(metrics.controlsInsideRow).toBeTruthy();
    expect(metrics.rowDisplay).toBe(width < 970 ? "grid" : "table-row");
    if (width >= 970) {
      expect(metrics.wrapOverflow).toBe("auto");
      expect(metrics.hasInternalTableScroll).toBeTruthy();
    }
  }
});

test("nutrition plan net carbohydrate totals stay unknown until every value is entered", async ({ page }) => {
  await page.setContent(`
    <section data-nutrition-plan-editor>
      <form data-plan-form></form>
      <table><tbody data-plan-rows>
        <tr class="nutrition-plan-row"><td><input data-macro="carbs" value="8"><input data-macro="fiber" value="2"><input data-macro="sugar-alcohols" value="1"></td><td data-row-net-carbs></td></tr>
        <tr class="nutrition-plan-row"><td><input data-macro="carbs" value="3"><input data-macro="fiber" value=""><input data-macro="sugar-alcohols" value=""></td><td data-row-net-carbs></td></tr>
      </tbody></table>
      <span data-total-fiber></span><span data-total-sugar-alcohols></span><span data-total-net-carbs></span>
    </section>
  `);
  await page.addScriptTag({
    content: fs.readFileSync(path.join(projectRoot, "assets/js/nutrition-plan-editor.js"), "utf8"),
  });
  await page.evaluate(() => document.dispatchEvent(new Event("DOMContentLoaded")));
  expect(await page.locator("[data-row-net-carbs]").nth(0).textContent()).toBe("5");
  expect(await page.locator("[data-row-net-carbs]").nth(1).textContent()).toBe("—");
  expect(await page.locator("[data-total-net-carbs]").textContent()).toBe("—");

  await page.locator('[data-macro="fiber"]').nth(1).fill("0");
  await page.locator('[data-macro="sugar-alcohols"]').nth(1).fill("0");
  expect(await page.locator("[data-total-net-carbs]").textContent()).toBe("8");
});

test("food library add, gram scaling, manual override, replace and JSON submission work", async ({ page }) => {
  await page.setContent(`
    <body class="nutrition-planner-page"><section class="nutrition-plan-editor nutrition-planner" data-nutrition-plan-editor style="--planner-accent:#3454d1">
      <form data-plan-form>
        <input type="hidden" name="day_number" value="1" data-current-day>
        <input type="hidden" name="items_json" data-items-json>
        <input type="hidden" name="action" data-plan-action>
        <button type="button" data-open-add-food>افزودن</button>
        <table class="nutrition-plan-table"><tbody data-plan-rows></tbody></table>
        <button type="submit" data-action="save">ذخیره</button>
      </form>
      <template data-plan-row-template>
        <tr class="nutrition-plan-row" data-meal-key="">
          <td><input type="hidden" name="item_day_number" value="1" data-day-number></td>
          <td><input type="hidden" name="item_food_id"><input name="item_name" required></td>
          <td><input name="item_amount"><input name="item_grams" data-grams></td>
          <td><select name="item_meal"><option value="lunch">ناهار</option><option value="breakfast">صبحانه</option><option value="dinner">شام</option><option value="snack">میان‌وعده</option><option value="pre_workout">قبل تمرین</option><option value="post_workout">بعد تمرین</option></select></td>
          <td><input name="item_meal_time"></td>
          <td><input name="item_calories" data-macro="calories"></td>
          <td><input name="item_protein" data-macro="protein"></td>
          <td><input name="item_carbs" data-macro="carbs"></td>
          <td><input name="item_fat" data-macro="fat"></td>
          <td><input name="item_fiber" data-macro="fiber"></td>
          <td><input name="item_sugar_alcohols" data-macro="sugar-alcohols"></td>
          <td data-row-net-carbs></td><td><input name="item_note"></td>
          <td><input name="item_macros_source" value="manual" data-macros-source><small data-macro-state></small><button type="button" data-replace-food>جایگزینی</button><button type="button" data-recalculate-macros>بازمحاسبه</button><button type="button" data-remove-row>حذف</button></td>
        </tr>
      </template>
      <dialog data-food-dialog>
        <label><input data-food-search></label><p data-food-dialog-message></p>
        <div data-food-results></div><button type="button" data-close-food-dialog>بستن</button>
      </dialog>
      <script id="nutrition-food-library" type="application/json">[
        {"id":1,"name":"جوی دوسر","description":"یک پیمانه","amount":"یک پیمانه","serving_grams":50,"nutrition_basis":"per_100_g","calories":200,"protein":20,"carbs":40,"fat":10,"fiber":4,"sugar_alcohols":2,"meal":"breakfast"},
        {"id":2,"name":"موز","description":"یک عدد","amount":"یک عدد","serving_grams":100,"nutrition_basis":"per_100_g","calories":90,"protein":1,"carbs":23,"fat":0.3,"fiber":2,"sugar_alcohols":0,"meal":"snack"}
      ]</script>
    </section></body>
  `);
  await addStyles(page, STYLES);
  await page.addScriptTag({
    content: fs.readFileSync(path.join(projectRoot, "assets/js/nutrition-plan-editor.js"), "utf8"),
  });
  await page.evaluate(() => document.dispatchEvent(new Event("DOMContentLoaded")));

  await page.locator("[data-open-add-food]").click();
  await page.locator("[data-food-search]").fill("جوی دوسر");
  await page.locator("[data-food-results] [data-food-id='1']").click();
  const row = page.locator(".nutrition-plan-row");
  await expect(row).toHaveAttribute("data-meal-key", "breakfast");
  const breakfastColor = await row.evaluate((element) => getComputedStyle(element).backgroundColor);
  await row.locator('[name="item_meal"]').selectOption("lunch");
  await expect(row).toHaveAttribute("data-meal-key", "lunch");
  const lunchColor = await row.evaluate((element) => getComputedStyle(element).backgroundColor);
  expect(lunchColor).not.toBe(breakfastColor);
  await row.locator('[name="item_meal"]').selectOption("dinner");
  await expect(row).toHaveAttribute("data-meal-key", "dinner");
  const dinnerColor = await row.evaluate((element) => getComputedStyle(element).backgroundColor);
  expect(dinnerColor).not.toBe(lunchColor);
  await row.locator('[name="item_meal"]').selectOption("snack");
  const snackColor = await row.evaluate((element) => getComputedStyle(element).backgroundColor);
  await row.locator('[name="item_meal"]').selectOption("pre_workout");
  const preWorkoutColor = await row.evaluate((element) => getComputedStyle(element).backgroundColor);
  await row.locator('[name="item_meal"]').selectOption("post_workout");
  const postWorkoutColor = await row.evaluate((element) => getComputedStyle(element).backgroundColor);
  expect(preWorkoutColor).toBe(snackColor);
  expect(postWorkoutColor).toBe(snackColor);
  await row.locator('[name="item_meal"]').selectOption("breakfast");
  await expect(row.locator('[name="item_grams"]')).toHaveValue("50");
  await expect(row.locator('[name="item_calories"]')).toHaveValue("100");

  await row.locator('[name="item_grams"]').fill("100");
  await expect(row.locator('[name="item_calories"]')).toHaveValue("200");
  await expect(row.locator('[name="item_amount"]')).toHaveValue("100 گرم · 2 × یک پیمانه");
  await row.locator('[name="item_protein"]').fill("30");
  await expect(row.locator("[data-macros-source]")).toHaveValue("manual");
  await row.locator("[data-recalculate-macros]").click();
  await expect(row.locator('[name="item_protein"]')).toHaveValue("20");
  await expect(row.locator("[data-macros-source]")).toHaveValue("auto");

  await row.locator("[data-replace-food]").click();
  await page.locator("[data-food-search]").fill("موز");
  await page.locator("[data-food-results] [data-food-id='2']").click();
  await expect(row.locator('[name="item_name"]')).toHaveValue("موز");
  await expect(row.locator('[name="item_calories"]')).toHaveValue("90");

  await page.locator("[data-plan-form]").evaluate((form) => form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));
  const payload = JSON.parse(await page.locator("[data-items-json]").inputValue());
  expect(payload).toHaveLength(1);
  expect(payload[0].food_id).toBe("2");
  expect(payload[0].macros_source).toBe("auto");
});
