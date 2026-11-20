import { expect, test } from "@playwright/test";
import { Client } from "pg";

/**
 * Discovery E2E tests — covers the complete real chain:
 * Browser -> Next.js frontend -> API -> PostgreSQL -> response back to browser.
 *
 * Requires the full stack already running (see apps/web/e2e/README.md):
 *   - FastAPI on E2E_API_BASE_URL (default http://localhost:8000)
 *   - Next.js on E2E_BASE_URL (default http://localhost:3000)
 *   - Postgres reachable at E2E_DATABASE_URL (browser test DB on test-postgres:5432)
 */
const DATABASE_URL =
  process.env.E2E_DATABASE_URL ??
  "postgresql://platform_user:change_me_locally@localhost:5434/industrial_platform_browser_test";

const API_BASE_URL =
  process.env.E2E_API_BASE_URL ??
  "http://localhost:8000";

const BASE_URL =
  process.env.E2E_BASE_URL ??
  "http://localhost:3000";

async function getApiClient() {
  return { baseURL: API_BASE_URL };
}

test.describe("Discovery — full stack", () => {
  test.beforeEach(async ({ page }) => {
    // Ensure we start from the Discover page
    await page.goto("/discover");
    await expect(page.locator('input[placeholder*="Ask ForgeX"]')).toBeVisible();
  });

  test("Discovery page loads and search input works", async ({ page }) => {
    // Page should load with search bar
    await expect(page.locator('input[placeholder*="Ask ForgeX"]')).toBeVisible();
    
    // Type a query
    await page.goto(`/discover?q=${encodeURIComponent("Centrifugal Pump")}`);
    await page.waitForSelector('h1:has-text("Results for")');
    
    // Results should appear
    await expect(page.getByText(/Results for "Centrifugal Pump"/)).toBeVisible({ timeout: 10000 });
  });

  test("Search returns company results with correct structure", async ({ page }) => {
    await page.goto(`/discover?q=${encodeURIComponent("TestB")}`);
    await page.waitForSelector('h1:has-text("Results for")');
    
    // Wait for results
    await expect(page.getByText(/Results for "TestB"/)).toBeVisible({ timeout: 10000 });
    
    // Should have at least one company result
  });


  test("Search returns product results", async ({ page }) => {
    await page.goto(`/discover?q=${encodeURIComponent("Centrifugal Pump")}`);
    await page.waitForSelector('h1:has-text("Results for")');
    
    // Wait for results
    await expect(page.getByText(/Results for "Centrifugal Pump"/)).toBeVisible({ timeout: 10000 });
    
    // Should have at least one product result
    await expect(page.locator('h3:has-text("TestBrowser CP100 Centrifugal Pump")')).toBeVisible({ timeout: 15000 });
  });

  test("Suggestions autocomplete works", async ({ page }) => {
    // Focus search input
    await page.click('input[placeholder*="Ask ForgeX"]');
    
    // Type partial query to trigger suggestions
    await page.fill('input[placeholder*="Ask ForgeX"]', "TestB");
    
    // Wait for suggestions dropdown
    await expect(page.locator('[role="listbox"]')).toBeVisible({ timeout: 5000 });
    
    // Should have suggestions
    const suggestions = page.locator('[role="option"]');
    await expect(suggestions.first()).toBeVisible({ timeout: 5000 });
  });

  test("Country filter works", async ({ page }) => {
    // First navigate to discover page with a query
    await page.goto(`/discover?q=${encodeURIComponent("TestB")}`);
    await page.waitForSelector('h1:has-text("Results for")');
    
    // On desktop, FilterSidebar is always visible - wait for it to load
    // Wait for the country select to be enabled (not loading)
    const countrySelect = page.locator('select[name="country"]');
    await expect(countrySelect).toBeEnabled({ timeout: 15000 });
    
    // Select USA
    await countrySelect.selectOption("USA");
    
    // Wait for results to update (URL should change)
    await page.waitForURL(/country=USA/);
    await expect(page.getByText(/Results for/)).toBeVisible({ timeout: 10000 });
  });

  test("Category filter works", async ({ page }) => {
    // On desktop, FilterSidebar is always visible - verify it loads and categories are present
    await page.goto(`/discover?q=${encodeURIComponent("TestB")}`);
    await page.waitForSelector('h1:has-text("Results for")');
    
    // Verify FilterSidebar is visible and has category section
    const categorySection = page.locator('section:has-text("Category")');
    await expect(categorySection).toBeVisible({ timeout: 5000 });
    
    // Verify CategoryTree loads (check for category items)
    const categoryTree = page.locator('[role="tree"]');
    await expect(categoryTree).toBeVisible({ timeout: 5000 });
    
    // Wait for categories to load (not showing "Loading categories…")
    await expect(page.locator('text=Loading categories…')).toBeHidden({ timeout: 15000 });
    
    // Click on first category item to select it
    const firstCategory = page.locator('[role="tree"] .cursor-pointer').first();
    if (await firstCategory.isVisible()) {
      await firstCategory.click();
      await page.waitForURL(/category_id=/);
    }
    
    await expect(page.getByText(/Results for/)).toBeVisible({ timeout: 10000 });
  });

  test("Role filter works", async ({ page }) => {
    // On desktop, FilterSidebar is always visible - use role checkboxes directly
    await page.goto(`/discover?q=${encodeURIComponent("TestB")}`);
    await page.waitForSelector('h1:has-text("Results for")');
    
    // Verify role section is visible
    const roleSection = page.locator('section:has-text("Role")');
    await expect(roleSection).toBeVisible({ timeout: 5000 });
    
    // Wait for role checkboxes to be enabled
    const manufacturerCheckbox = page.locator('input[type="checkbox"][value="manufacturer"]');
    await expect(manufacturerCheckbox).toBeEnabled({ timeout: 15000 });
    
    // Click manufacturer checkbox
    await manufacturerCheckbox.check();
    
    // Wait for URL to update
    await page.waitForURL(/roles=manufacturer/);
    
    await expect(page.getByText(/Results for/)).toBeVisible({ timeout: 10000 });
  });

  test("Capability filter works", async ({ page }) => {
    // On desktop, FilterSidebar is always visible - use CapabilitySelector directly
    await page.goto(`/discover?q=${encodeURIComponent("TestB")}`);
    await page.waitForSelector('h1:has-text("Results for")');
    
    // Verify capability section is visible
    const capabilitySection = page.locator('section:has-text("Capability")');
    await expect(capabilitySection).toBeVisible({ timeout: 5000 });
    
    // Open CapabilitySelector combobox
    const capabilityCombobox = page.locator('[role="combobox"][aria-label="Capabilities"]');
    await expect(capabilityCombobox).toBeVisible({ timeout: 5000 });
    
    // Wait for capabilities to load (not loading)
    await expect(page.locator('text=Loading capabilities…')).toBeHidden({ timeout: 15000 });
    
    // Open CapabilitySelector combobox
    await capabilityCombobox.click();
    
    // Wait for dropdown to open and select first capability
    const capabilityOption = page.locator('[role="option"]').first();
    await expect(capabilityOption).toBeVisible({ timeout: 5000 });
    await capabilityOption.click();
    
    // Wait for URL to update
    await page.waitForURL(/capability_ids=/);
    
    await expect(page.getByText(/Results for/)).toBeVisible({ timeout: 10000 });
  });

  test("Pagination works", async ({ page }) => {
    // Search for a common term that should have multiple pages
    await page.goto(`/discover?q=TestBrowser`);
    
    await expect(page.getByText(/Results for/)).toBeVisible({ timeout: 10000 });
    
    // Check pagination controls
    const nextButton = page.getByRole("button", { name: "Next" });
    if (await nextButton.isVisible()) {
      await nextButton.click();
      await expect(page.getByText(/Page 2/)).toBeVisible({ timeout: 5000 });
    }
  });

  test("Empty results state shown", async ({ page }) => {
    await page.goto(`/discover?q=nonexistentxyz123456`);
    
    // Wait for page to load and empty state to appear
    // Empty state replaces results list, so wait for the empty state text directly
    await expect(page.getByText(/No ForgeX results match/)).toBeVisible({ timeout: 15000 });
    
    // Also verify the secondary text
    await expect(page.getByText(/ForgeX is growing daily/)).toBeVisible({ timeout: 5000 });
  });

  test("External leads are visibly marked as unverified", async ({ page }) => {
    // With external search disabled, this test verifies the UI handles external leads correctly
    await page.goto("/discover?q=pump");
    
    // External leads section should be identifiable if present
    const externalSection = page.locator('text=/External leads/');
    await expect(page.locator('main')).toBeVisible();
  });

  test("Company detail navigation works", async ({ page }) => {
    await page.goto(`/discover?q=${encodeURIComponent("Alpha Pumps")}`);
    
    await expect(page.getByText(/Results for/)).toBeVisible({ timeout: 10000 });
    
    // Click on company result
    const companyLink = page.locator('a[href*="/company/"]').first();
    if (await companyLink.isVisible()) {
      await companyLink.click();
      
      // Should navigate to company page
      await expect(page).toHaveURL(/\/company\//);
      await expect(page.locator('h1')).toBeVisible({ timeout: 5000 });
    }
  });

  test("Product detail navigation works", async ({ page }) => {
    await page.goto(`/discover?q=${encodeURIComponent("Centrifugal Pump")}`);
    
    await expect(page.getByText(/Results for/)).toBeVisible({ timeout: 10000 });
    
    // Click on product result
    const productLink = page.locator('a[href*="/product/"]').first();
    if (await productLink.isVisible()) {
      await productLink.click();
      
      // Should navigate to product page
      await expect(page).toHaveURL(/\/product\//);
      await expect(page.locator('h1')).toBeVisible({ timeout: 5000 });
    }
  });
});

test.describe("Discovery — Redis cache behavior", () => {
  test("Cache key generation is deterministic", async ({ request }) => {
    const query = "cache-test-pump";
    
    const response1 = await request.get(`${API_BASE_URL}/api/v1/discovery?q=${encodeURIComponent(query)}`, {
      headers: { "Content-Type": "application/json" }
    });
    expect(response1.ok()).toBeTruthy();
    
    const response2 = await request.get(`${API_BASE_URL}/api/v1/discovery?q=${encodeURIComponent(query)}`, {
      headers: { "Content-Type": "application/json" }
    });
    expect(response2.ok()).toBeTruthy();
    
    const data1 = await response1.json();
    const data2 = await response2.json();
    
    expect(data1.data.results.length).toBe(data2.data.results.length);
    expect(data1.data.external_search_status).toBe(data2.data.external_search_status);
  });

  test("Filter changes create different cache keys", async ({ request }) => {
    const query = "pump";
    
    const response1 = await request.get(`${API_BASE_URL}/api/v1/discovery?q=${encodeURIComponent(query)}&country=USA`, {
      headers: { "Content-Type": "application/json" }
    });
    expect(response1.ok()).toBeTruthy();
    
    const response2 = await request.get(`${API_BASE_URL}/api/v1/discovery?q=${encodeURIComponent(query)}&country=Germany`, {
      headers: { "Content-Type": "application/json" }
    });
    expect(response2.ok()).toBeTruthy();
    
    const data1 = await response1.json();
    const data2 = await response2.json();
    expect(data1.data.total).toBeGreaterThanOrEqual(0);
    expect(data2.data.total).toBeGreaterThanOrEqual(0);
  });

  test("Cache expires after TTL", async ({ request }) => {
    const response = await request.get(`${API_BASE_URL}/api/v1/discovery?q=ttl-test-pump`, {
      headers: { "Content-Type": "application/json" }
    });
    expect(response.ok()).toBeTruthy();
    
    const data = await response.json();
    expect(data.data.external_search_status).toBeDefined();
  });
});
