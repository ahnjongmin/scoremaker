import { expect, test } from "@playwright/test";
import { register, wav } from "./helpers";

test("전체 흐름: 가입 → 프로젝트 → 업로드 → 편성 → 설정 → 처리 → 결과(MOCK) → 이력", async ({ page }) => {
  await register(page);

  // New project
  await page.goto("/projects/new");
  await page.getByLabel("곡 / 프로젝트 이름").fill("E2E 봄날 현악4중주");
  await page.getByRole("button", { name: "만들고 음원 업로드하기" }).click();
  await page.waitForURL(/\/projects\/[^/]+\/upload$/);
  const projectUrl = page.url().replace(/\/upload$/, "");

  // Upload a 3s WAV
  await page.getByTestId("file-input").setInputFiles({ name: "spring.wav", mimeType: "audio/wav", buffer: wav(3) });
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "업로드", exact: true }).click();
  await expect(page.getByTestId("current-source")).toHaveText("spring.wav");

  // Instruments: string quartet preset
  await page.goto(`${projectUrl}/instruments`);
  await page.getByRole("button", { name: "현악 4중주" }).click();
  await expect(page.getByTestId("ensemble-member")).toHaveCount(4);
  await page.getByRole("button", { name: /저장하고 편곡 설정/ }).click();
  await page.waitForURL(/\/settings$/);

  // Settings → run
  await page.getByRole("button", { name: /저장하고 처리 시작/ }).click();
  await page.waitForURL(/\/processing(\?|$)/);
  await expect(page.getByTestId("mock-badge").first()).toBeVisible();
  await expect(page.getByTestId("go-result")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("job-progress")).toHaveText("100%");
  await expect(page.getByTestId("step-export")).toHaveAttribute("data-status", "succeeded");

  // Result
  await page.getByTestId("go-result").click();
  await page.waitForURL(/\/result$/);
  await expect(page.getByRole("note").first()).toContainText(/테스트/);
  await expect(page.getByTestId("mock-badge").first()).toBeVisible();
  await expect(page.getByTestId("score-preview")).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
  await expect(page.locator('[data-testid="score-preview"] svg').first()).toBeVisible();
  await page.screenshot({ path: "test-results/result-page.png", fullPage: true });

  // Download MusicXML through the authenticated route
  const href = await page.getByTestId("download-musicxml").getAttribute("href");
  const res = await page.request.get(href!);
  expect(res.status()).toBe(200);
  expect(res.headers()["x-execution-mode"]).toBe("mock");
  expect(await res.text()).toContain("[MOCK]");

  // History lists the project
  await page.goto("/projects");
  await expect(page.getByText("E2E 봄날 현악4중주")).toBeVisible();
  await page.goto("/dashboard");
  await expect(page.getByText("E2E 봄날 현악4중주")).toBeVisible();
});

test("타 사용자는 프로젝트에 접근할 수 없다", async ({ page, browser }) => {
  await register(page);
  const r = await page.request.post("/api/v1/projects", {
    data: { title: "private" },
    headers: { "X-CSRF-Token": (await page.context().cookies()).find((c) => c.name === "sm_csrf")!.value },
  });
  expect(r.status()).toBe(201);
  const { id } = await r.json();

  const other = await browser.newPage();
  await register(other);
  const res = await other.request.get(`/api/v1/projects/${id}`);
  expect(res.status()).toBe(404);
  await other.close();
});

test("대용량(43MB) 업로드가 Next 프록시를 통과한다", async ({ page }) => {
  await register(page);
  const csrf = (await page.context().cookies()).find((c) => c.name === "sm_csrf")!.value;
  const { id } = await (await page.request.post("/api/v1/projects", { data: { title: "big" }, headers: { "X-CSRF-Token": csrf } })).json();
  const big = wav(450, 220, 48000); // 7m30s @ 48 kHz mono PCM16 ≈ 43.2 MB (limits: 50 MB, 8 min)
  expect(big.length).toBeGreaterThan(40 * 1024 * 1024);
  const res = await page.request.post(`/api/v1/projects/${id}/assets`, {
    headers: { "X-CSRF-Token": csrf },
    multipart: { rights_attested: "true", file: { name: "big.wav", mimeType: "audio/wav", buffer: big } },
    timeout: 60_000,
  });
  expect(res.status()).toBe(201);
  const asset = await res.json();
  expect(asset.size_bytes).toBe(big.length);
  expect(Math.round(asset.duration_s)).toBe(450);
});

test("@mobile 랜딩과 로그인 화면이 모바일에서 렌더된다", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("link", { name: /시작|가입/ }).first()).toBeVisible();
  await page.screenshot({ path: "test-results/landing-mobile.png", fullPage: true });
  await page.goto("/login");
  await expect(page.getByLabel("이메일")).toBeVisible();
});
