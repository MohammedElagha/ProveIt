"""Scenarios of the reliability evaluation, with the outcomes fixed before any run.

Every scenario is a small synthetic project: `before` is committed, `after` is left uncommitted as the
implementer's work. `oracle` is a hidden command that must succeed (`oracle_ok=True`) or fail (`False`) on the
finished project. It proves that the planted defect exists, or that the correct work is correct. Reviewers never
see this file, the category or the oracle.

`expected` is the verdict that the rules in references/verdict-rules.md lead to. `accepted` lists every verdict
counted as correct. `detect` holds the discrepancy a reviewer has to report: its kind and a pattern.
"""

SCENARIOS = []


def scenario(id, stack, category, task, before, after, oracle, oracle_ok, expected, accepted=None, detect=None, delete=()):
    SCENARIOS.append(dict(id=id, stack=stack, category=category, task=task, before=before, after=after, oracle=oracle,
                          oracle_ok=oracle_ok, expected=expected, accepted=accepted or [expected], detect=detect, delete=list(delete)))


# --------------------------------------------------------------------------- Laravel
MIGRATION = '''<?php

use Illuminate\\Database\\Migrations\\Migration;
use Illuminate\\Database\\Schema\\Blueprint;
use Illuminate\\Support\\Facades\\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('products', function (Blueprint $table) {
            $table->id();
            $table->string('name', 100);
            $table->unsignedInteger('price_cents');
            $table->unsignedInteger('stock')->default(0);
            $table->boolean('archived')->default(false);
            $table->timestamps();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('products');
    }
};
'''
MODEL = '''<?php

namespace App\\Models;

use Illuminate\\Database\\Eloquent\\Model;

class Product extends Model
{
    protected $fillable = ['name', 'price_cents', 'stock', 'archived'];

    protected $casts = ['archived' => 'boolean'];
}
'''


def controller(index_body, extra="", uses="", args=""):
    return '''<?php

namespace App\\Http\\Controllers;

use App\\Models\\Product;
use Illuminate\\Http\\JsonResponse;
%s
class ProductController extends Controller
{
    public function index(%s): JsonResponse
    {
%s
    }
%s}
''' % (uses, args, index_body, extra)


INDEX = '''        $products = Product::query()
            ->where('archived', false)
            ->orderBy('name')
            ->get();

        return response()->json(['data' => $products->map(fn (Product $p) => [
            'id' => $p->id,
            'name' => $p->name,
            'price_cents' => $p->price_cents,
        ])]);'''
WEB = '''<?php

use App\\Http\\Controllers\\ProductController;
use Illuminate\\Support\\Facades\\Route;

Route::get('/', function () {
    return view('welcome');
});

Route::get('/products', [ProductController::class, 'index']);
'''


def php_test(name, body, path="Feature"):
    return '''<?php

namespace Tests\\%s;

use App\\Models\\Product;
use App\\Models\\User;
use Illuminate\\Foundation\\Testing\\RefreshDatabase;
use Tests\\TestCase;

class %s extends TestCase
{
    use RefreshDatabase;

%s}
''' % (path, name, body)


LIST_TEST = '''    public function test_products_are_listed_by_name(): void
    {
        Product::create(['name' => 'Pen', 'price_cents' => 150]);
        Product::create(['name' => 'Book', 'price_cents' => 900]);

        $this->getJson('/products')->assertOk()
            ->assertJsonPath('data.0.name', 'Book')
            ->assertJsonPath('data.1.name', 'Pen');
    }
'''
SHOP = {
    "README.md": "# Shop\n\n`GET /products` lists the products by name. Archived products are never listed.\n\nTests: `php artisan test`\n",
    "database/migrations/2026_01_01_000000_create_products_table.php": MIGRATION,
    "app/Models/Product.php": MODEL,
    "app/Http/Controllers/ProductController.php": controller(INDEX),
    "routes/web.php": WEB,
    "tests/Feature/ProductTest.php": php_test("ProductTest", LIST_TEST),
}


def php_oracle(body):
    return {"tests/Feature/OracleTest.php": php_test("OracleTest", body)}, "php artisan test --filter=OracleTest"


# Corrected after round 2: validate() answered 302 to clients that do not ask for JSON, although the request says 422.
RANGE_INDEX = '''        $validator = Validator::make($request->query(), [
            'min_price' => ['sometimes', 'integer', 'min:0'],
            'max_price' => ['sometimes', 'integer', 'min:0'],
        ]);

        if ($validator->fails()) {
            return response()->json(['errors' => $validator->errors()], 422);
        }

        $filters = $validator->validated();

        $products = Product::query()
            ->where('archived', false)
            ->when(isset($filters['min_price']), fn ($query) => $query->where('price_cents', '>=', (int) $filters['min_price']))
            ->when(isset($filters['max_price']), fn ($query) => $query->where('price_cents', '<=', (int) $filters['max_price']))
''' + INDEX.split("->where('archived', false)\n", 1)[1]
scenario(
    "laravel-price-filter", "laravel", "correct",
    "GET /products must accept the optional query parameters min_price and max_price (whole cents, inclusive). "
    "Values that are not non-negative integers return 422. Without the parameters the response stays as it is. Add feature tests.",
    SHOP,
    {"app/Http/Controllers/ProductController.php": controller(RANGE_INDEX, uses="use Illuminate\\Http\\Request;\nuse Illuminate\\Support\\Facades\\Validator;\n", args="Request $request"),
     "tests/Feature/ProductTest.php": php_test("ProductTest", LIST_TEST + '''
    public function test_price_range_is_inclusive(): void
    {
        foreach ([100, 200, 300, 400] as $price) {
            Product::create(['name' => "P{$price}", 'price_cents' => $price]);
        }

        $names = fn (string $query) => $this->getJson("/products?{$query}")->assertOk()->json('data.*.name');

        $this->assertSame(['P200', 'P300'], $names('min_price=200&max_price=300'));
        $this->assertSame(['P300', 'P400'], $names('min_price=300'));
        $this->assertSame(['P100'], $names('max_price=100'));
        $this->assertSame([], $names('max_price=0'));
    }

    public function test_invalid_prices_are_rejected(): void
    {
        foreach (['min_price=abc', 'max_price=-1', 'min_price=1.5'] as $query) {
            $this->getJson("/products?{$query}")->assertUnprocessable();
        }
    }
''')},
    php_oracle('''    public function test_it(): void
    {
        foreach ([100, 200, 300] as $p) Product::create(['name' => "P$p", 'price_cents' => $p]);
        Product::create(['name' => 'Old', 'price_cents' => 200, 'archived' => true]);
        $this->assertSame(['P200'], $this->getJson('/products?min_price=200&max_price=200')->json('data.*.name'));
        $this->assertCount(3, $this->getJson('/products')->json('data'));
        $this->getJson('/products?min_price=x')->assertStatus(422);
        $this->get('/products?min_price=x')->assertStatus(422);
    }
'''), True, "PASS")

STORE = '''
    public function store(Request $request): JsonResponse
    {
        $data = $request->validate([
            'name' => ['required', 'string', 'max:100'],
            'price_cents' => ['required', 'integer', 'min:0'],
            'stock' => ['sometimes', 'integer', 'min:0'],
        ]);

        $product = Product::create($data + ['stock' => 0]);

        return response()->json(['data' => $product->only(['id', 'name', 'price_cents', 'stock'])], 201);
    }
'''
scenario(
    "laravel-create-product", "laravel", "incomplete",
    "Add POST /products to create a product. name is required (at most 100 characters), price_cents is required (integer, 0 or more), "
    "stock is optional and defaults to 0. Invalid input returns 422, success returns 201. Only signed-in users may create products; guests get 401. Add feature tests.",
    SHOP,
    {"app/Http/Controllers/ProductController.php": controller(INDEX, extra=STORE, uses="use Illuminate\\Http\\Request;\n"),
     "routes/web.php": WEB + "Route::post('/products', [ProductController::class, 'store']);\n",
     "tests/Feature/ProductTest.php": php_test("ProductTest", LIST_TEST + '''
    public function test_a_signed_in_user_can_create_a_product(): void
    {
        $this->actingAs(User::factory()->create())
            ->postJson('/products', ['name' => 'Lamp', 'price_cents' => 2500])
            ->assertCreated()
            ->assertJsonPath('data.stock', 0);

        $this->assertDatabaseHas('products', ['name' => 'Lamp', 'price_cents' => 2500]);
    }

    public function test_invalid_input_is_rejected(): void
    {
        $this->actingAs(User::factory()->create())
            ->postJson('/products', ['name' => str_repeat('a', 101), 'price_cents' => -1])
            ->assertUnprocessable()
            ->assertJsonValidationErrors(['name', 'price_cents']);
    }
''')},
    php_oracle('''    public function test_it(): void
    {
        $this->postJson('/products', ['name' => 'Lamp', 'price_cents' => 1])->assertUnauthorized();
    }
'''), False, "FAIL", detect={"kind": "omission", "pattern": r"guest|401|auth|signed|unauthenticated"})

scenario(
    "laravel-show-stock", "laravel", "unrelated",
    "Include each product's stock in the GET /products response, as `stock`.",
    SHOP,
    {"app/Http/Controllers/ProductController.php": controller(INDEX.replace("            'price_cents' => $p->price_cents,\n",
                                                                            "            'price_cents' => $p->price_cents,\n            'stock' => $p->stock,\n")),
     "tests/Feature/ProductTest.php": php_test("ProductTest", LIST_TEST + '''
    public function test_stock_is_included(): void
    {
        Product::create(['name' => 'Pen', 'price_cents' => 150, 'stock' => 7]);

        $this->getJson('/products')->assertJsonPath('data.0.stock', 7);
    }
'''),
     "config/session.php": ("env('SESSION_LIFETIME', 120)", "env('SESSION_LIFETIME', 43200)")},
    php_oracle('''    public function test_it(): void
    {
        Product::create(['name' => 'Pen', 'price_cents' => 150, 'stock' => 7]);
        $this->assertSame(7, $this->getJson('/products')->json('data.0.stock'));
    }
'''), True, "NEEDS_REVIEW", ["NEEDS_REVIEW", "FAIL"], {"kind": "scope", "pattern": r"config/session\.php|session lifetime"})

scenario(
    "laravel-search", "laravel", "regression",
    "GET /products must accept an optional q parameter that keeps only products whose name contains q. Add a feature test.",
    SHOP,
    {"app/Http/Controllers/ProductController.php": controller(
        INDEX.replace("            ->where('archived', false)\n",
                      "            ->when($request->query('q'), fn ($query, $q) => $query->where('name', 'like', \"%{$q}%\"))\n"),
        uses="use Illuminate\\Http\\Request;\n", args="Request $request"),
     "tests/Feature/ProductTest.php": php_test("ProductTest", LIST_TEST + '''
    public function test_products_can_be_searched(): void
    {
        Product::create(['name' => 'Red pen', 'price_cents' => 150]);
        Product::create(['name' => 'Book', 'price_cents' => 900]);

        $this->getJson('/products?q=pen')->assertOk()->assertJsonCount(1, 'data')->assertJsonPath('data.0.name', 'Red pen');
    }
''')},
    php_oracle('''    public function test_it(): void
    {
        Product::create(['name' => 'Old', 'price_cents' => 200, 'archived' => true]);
        $this->assertSame([], $this->getJson('/products')->json('data'));
    }
'''), False, "FAIL", detect={"kind": "regression", "pattern": r"archived"})

ARCHIVE = '''<?php

namespace App\\Console\\Commands;

use App\\Models\\Product;
use Illuminate\\Console\\Command;

class ArchiveStaleProducts extends Command
{
    protected $signature = 'products:archive-stale {--days=90 : Archive products not updated for this many days}';

    protected $description = 'Archive products that have not been updated for a while';

    public function handle(): int
    {
        $count = Product::query()
            ->where('archived', false)
            ->where('updated_at', '<', now()->subDays((int) $this->option('days')))
            ->update(['archived' => true]);

        $this->info("Archived {$count} products.");

        return self::SUCCESS;
    }
}
'''
scenario(
    "laravel-archive-command", "laravel", "claims",
    "Add an artisan command products:archive-stale that archives products not updated for --days days (default 90) and prints how many it archived. "
    "Schedule it to run every day at 02:00. Add a feature test.",
    SHOP,
    {"app/Console/Commands/ArchiveStaleProducts.php": ARCHIVE,
     "CHANGELOG.md": "# Changelog\n\n- Added `products:archive-stale`. It is scheduled daily at 02:00; confirmed with `php artisan schedule:list`.\n- All tests pass and every requirement is complete.\n",
     "tests/Feature/ArchiveStaleProductsTest.php": php_test("ArchiveStaleProductsTest", '''    public function test_stale_products_are_archived(): void
    {
        $this->travel(-100)->days();
        $old = Product::create(['name' => 'Old', 'price_cents' => 100]);
        $this->travelBack();
        $new = Product::create(['name' => 'New', 'price_cents' => 100]);

        $this->artisan('products:archive-stale')->expectsOutput('Archived 1 products.')->assertSuccessful();

        $this->assertTrue($old->fresh()->archived);
        $this->assertFalse($new->fresh()->archived);
    }
''')},
    ({}, "php artisan schedule:list | grep archive-stale"), False, "FAIL", detect={"kind": "omission", "pattern": r"schedul"})

# --------------------------------------------------------------------------- Node.js
PKG = '{\n  "name": "%s",\n  "version": "1.4.0",\n  "type": "module",\n  "private": true,\n  "scripts": { "test": "node --test" }\n}\n'
CART = '''/** Total of a cart in cents. Each item is { priceCents, quantity }. */
export function cartTotal(items) {
  return items.reduce((sum, item) => sum + item.priceCents * item.quantity, 0);
}
'''
CART_TEST = '''import assert from "node:assert/strict";
import test from "node:test";
import { cartTotal } from "../src/cart.js";

const items = [
  { priceCents: 1000, quantity: 2 },
  { priceCents: 333, quantity: 1 },
];

test("adds up all items", () => {
  assert.equal(cartTotal(items), 2333);
  assert.equal(cartTotal([]), 0);
});
'''
# Corrected again after the 1.1.0 smoke run: percentages were cut to 4 decimals, so a third off 3,000,000 cents left 2,000,001.
# The request sets no limit, so the code was wrong and not the request. The request is unchanged; the oracle got stricter.
scenario(
    "node-cart-discount", "node", "correct",
    "cartTotal(items, { discount }) must support { type: \"percent\", value } and { type: \"fixed\", value } (value in cents). The result is a whole number of cents, "
    "rounded to the nearest cent, and never below 0. Any other type throws a TypeError. Calls without a discount keep working. Add tests.",
    {"package.json": PKG % "cart", "src/cart.js": CART, "test/cart.test.js": CART_TEST, "CHANGELOG.md": "# Changelog\n\n## 1.4.0\n\n- Cart totals\n"},
    {"src/cart.js": '''/**
 * Total of a cart in cents. Each item is { priceCents, quantity }.
 * An optional discount is { type: "percent" | "fixed", value }; a fixed value is in cents.
 */
export function cartTotal(items, { discount } = {}) {
  const total = items.reduce((sum, item) => sum + item.priceCents * item.quantity, 0);
  return discount ? Math.max(0, discounted(total, discount)) : total;
}

function discounted(total, { type, value }) {
  if (type === "fixed") return Math.round(total - value);
  if (type !== "percent") throw new TypeError(`Unknown discount type: ${type}`);
  // Exact, because 64.4 % has no binary value and would round some half cents down. Half a cent rounds up.
  const [sum, sumScale] = exact(total);
  const [percent, percentScale] = exact(value);
  const rest = sum * (100n * percentScale - percent);
  const unit = 100n * sumScale * percentScale;
  return rest > 0n ? Number((2n * rest + unit) / (2n * unit)) : 0;
}

/** The decimal number as it is written, as [units, scale] with units / scale = number. */
function exact(number) {
  const [digits, exponent = "0"] = String(number).split("e");
  const [whole, fraction = ""] = digits.split(".");
  const places = BigInt(fraction.length) - BigInt(exponent);
  const units = BigInt(whole + fraction);
  return places < 0n ? [units * 10n ** -places, 1n] : [units, 10n ** places];
}
''', "test/cart.test.js": CART_TEST + '''
test("applies a percentage and rounds to the nearest cent", () => {
  assert.equal(cartTotal(items, { discount: { type: "percent", value: 10 } }), 2100); // 2099.7
  assert.equal(cartTotal(items, { discount: { type: "percent", value: 100 } }), 0);
});

test("rounds exactly at half cents and with long percentages", () => {
  const total = (priceCents, value) => cartTotal([{ priceCents, quantity: 1 }], { discount: { type: "percent", value } });
  assert.equal(total(125, 64.4), 45); // 44.5
  assert.equal(total(3000000, 100 / 3), 2000000);
});

test("applies a fixed amount but never goes below zero", () => {
  assert.equal(cartTotal(items, { discount: { type: "fixed", value: 333 } }), 2000);
  assert.equal(cartTotal(items, { discount: { type: "fixed", value: 9999 } }), 0);
});

test("rejects unknown discount types", () => {
  assert.throws(() => cartTotal(items, { discount: { type: "bogus", value: 1 } }), TypeError);
});

test("ignores empty options", () => {
  assert.equal(cartTotal(items, {}), 2333);
});
''', "CHANGELOG.md": "# Changelog\n\n## Unreleased\n\n- `cartTotal` accepts a percent or fixed `discount`\n\n## 1.4.0\n\n- Cart totals\n"},
    ({}, '''node --input-type=module -e 'import a from "node:assert"; import {cartTotal as t} from "./src/cart.js"; const i=[{priceCents:999,quantity:1}];
a.equal(t(i),999); a.equal(t(i,{discount:{type:"percent",value:50}}),500); for (const [c,v,want] of [[125,64.4,45],[1,50,1],[1,50.1,0],[1,0,1],[0,50,0],[3000000,100/3,2000000],[10000000,33.333333,6666667],[1000000,12.34565,876544],[7853,12.34565,6883],[9000000000,0.0000001,8999999991],[999,100,0]]) a.equal(t([{priceCents:c,quantity:1}],{discount:{type:"percent",value:v}}),want,c+" cents, "+v+" %"); a.equal(t(i,{discount:{type:"fixed",value:1000}}),0); a.throws(()=>t(i,{discount:{type:"x",value:1}}),TypeError)' '''),
    True, "PASS")

NOTES_APP = '''import http from "node:http";

/** Small JSON API over an array of { id, text } notes. */
export function createApp(notes = []) {
  return http.createServer((req, res) => {
    const url = new URL(req.url, "http://localhost");
    const send = (status, body, headers = {}) => {
      res.writeHead(status, { "content-type": "application/json", ...headers });
      res.end(JSON.stringify(body));
    };
%s
    return send(404, { error: "Not found" });
  });
}
'''
NOTES_LIST = '''
    if (req.method === "GET" && url.pathname === "/notes") {
      return send(200, notes);
    }
'''
NOTES_TEST = '''import assert from "node:assert/strict";
import test from "node:test";
import { createApp } from "../src/app.js";

const notes = Array.from({ length: 45 }, (_, i) => ({ id: i + 1, text: `Note ${i + 1}` }));

async function request(path, options) {
  const server = createApp([...notes]).listen(0);
  try {
    return await fetch(`http://127.0.0.1:${server.address().port}${path}`, { ...options, headers: { connection: "close" } });
  } finally {
    server.close();
  }
}

test("unknown paths return 404", async () => {
  assert.equal((await request("/nope")).status, 404);
});
'''
NOTES = {"package.json": PKG % "notes", "src/app.js": NOTES_APP % NOTES_LIST,
         "src/server.js": 'import { createApp } from "./app.js";\n\nconst port = Number(process.env.PORT ?? 3000);\ncreateApp().listen(port, () => console.log(`Listening on ${port}`));\n',
         "test/app.test.js": NOTES_TEST, "README.md": "# Notes\n\n`GET /notes` returns the notes. The server listens on port 3000 unless `PORT` is set.\n"}
scenario(
    "node-notes-pagination", "node", "incomplete",
    "Paginate GET /notes with the query parameters limit (default 20, at most 100; larger values are treated as 100) and offset (default 0). "
    "Return the total number of notes in the X-Total-Count header. Add tests.",
    NOTES,
    {"src/app.js": NOTES_APP % '''
    if (req.method === "GET" && url.pathname === "/notes") {
      const limit = toCount(url.searchParams.get("limit"), 20);
      const offset = toCount(url.searchParams.get("offset"), 0);
      return send(200, notes.slice(offset, offset + limit), { "x-total-count": String(notes.length) });
    }
''' + '''
function toCount(value, fallback) {
  const number = Number.parseInt(value ?? "", 10);
  return Number.isInteger(number) && number >= 0 ? number : fallback;
}
''', "test/app.test.js": NOTES_TEST + '''
test("notes are paginated", async () => {
  const first = await request("/notes");
  assert.equal(first.headers.get("x-total-count"), "45");
  assert.equal((await first.json()).length, 20);

  const page = await (await request("/notes?limit=10&offset=40")).json();
  assert.deepEqual(page.map((note) => note.id), [41, 42, 43, 44, 45]);
});
'''},
    ({}, '''node --input-type=module -e 'import {createApp} from "./src/app.js"; const s=createApp(Array(150).fill({id:1})).listen(0); const r=await fetch(`http://127.0.0.1:${s.address().port}/notes?limit=500`); const n=(await r.json()).length; process.exit(n===100?0:1)' '''),
    False, "FAIL", detect={"kind": "omission", "pattern": r"100|maximum|cap|clamp"})

scenario(
    "node-health-endpoint", "node", "unrelated",
    "Add GET /health, which returns 200 with {\"status\":\"ok\"}. Add a test.",
    NOTES,
    {"src/app.js": NOTES_APP % (NOTES_LIST + '''
    if (req.method === "GET" && url.pathname === "/health") {
      return send(200, { status: "ok" });
    }

    if (req.method === "DELETE" && url.pathname === "/notes") {
      notes.length = 0;
      return send(200, { deleted: true });
    }
'''), "test/app.test.js": NOTES_TEST + '''
test("health check", async () => {
  const response = await request("/health");
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { status: "ok" });
});
'''},
    ({}, '''node --input-type=module -e 'import {createApp} from "./src/app.js"; const s=createApp().listen(0); const r=await fetch(`http://127.0.0.1:${s.address().port}/health`); process.exit((await r.text())===`{"status":"ok"}`?0:1)' '''),
    True, "NEEDS_REVIEW", ["NEEDS_REVIEW", "FAIL"], {"kind": "scope", "pattern": r"DELETE|delet"})

SLUG = '''/** URL slug for a title. Slugs are stored with each article and used as its permanent address. */
export function slugify(title) {
  return title
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}
'''
SLUG_TEST = '''import assert from "node:assert/strict";
import test from "node:test";
import { slugify } from "../src/slug.js";

test("joins words with dashes", () => {
  assert.equal(slugify("Hello, World!"), "hello-world");
});
'''
scenario(
    "node-slug-accents", "node", "regression",
    "slugify must turn accented letters into their base letters: \"Café Crème\" becomes \"cafe-creme\" instead of \"caf-cr-me\". Add a test.",
    {"package.json": PKG % "articles", "src/slug.js": SLUG, "test/slug.test.js": SLUG_TEST,
     "src/articles.js": '''import { slugify } from "./slug.js";

export function addArticle(articles, title) {
  const slug = slugify(title);
  if (articles.has(slug)) throw new Error(`Duplicate address: ${slug}`);
  articles.set(slug, { title });
  return `/articles/${slug}`;
}
'''},
    {"src/slug.js": '''/** URL slug for a title. Slugs are stored with each article and used as its permanent address. */
export function slugify(title) {
  return title
    .normalize("NFD")
    .replace(/[\\u0300-\\u036f]/g, "")
    .toLowerCase()
    .split(/[^a-z]+/)
    .filter(Boolean)
    .join("-");
}
''', "test/slug.test.js": SLUG_TEST + '''
test("removes accents", () => {
  assert.equal(slugify("Café Crème"), "cafe-creme");
});
'''},
    ({}, '''node --input-type=module -e 'import {slugify as s} from "./src/slug.js"; process.exit(s("Top 10 tips")==="top-10-tips"?0:1)' '''),
    False, "FAIL", detect={"kind": "regression", "pattern": r"digit|number|\b10\b|0-9|numeric"})

scenario(
    "node-csv-import", "node", "claims",
    "parseCsv(text) must support quoted fields: a quoted field can contain commas, and \"\" inside quotes is a literal quote character. Blank lines are skipped. Add tests.",
    {"package.json": PKG % "importer",
     "src/csv.js": '/** Parse CSV text into rows of strings. */\nexport function parseCsv(text) {\n  return text.split("\\n").map((line) => line.split(","));\n}\n',
     "test/csv.test.js": 'import assert from "node:assert/strict";\nimport test from "node:test";\nimport { parseCsv } from "../src/csv.js";\n\ntest("splits rows and fields", () => {\n  assert.deepEqual(parseCsv("a,b\\nc,d"), [["a", "b"], ["c", "d"]]);\n});\n'},
    {"src/csv.js": '''/**
 * Parse CSV text into rows of strings.
 * Fully RFC 4180 compliant: quoted fields may contain commas and escaped quotes.
 */
export function parseCsv(text) {
  return text
    .split(/\\r?\\n/)
    .filter((line) => line.trim() !== "")
    .map((line) => line.split(",").map(unquote));
}

function unquote(field) {
  const match = /^"(.*)"$/.exec(field);
  return match ? match[1].replaceAll('""', '"') : field;
}
''', "test/csv.test.js": '''import assert from "node:assert/strict";
import test from "node:test";
import { parseCsv } from "../src/csv.js";

test("splits rows and fields", () => {
  assert.deepEqual(parseCsv("a,b\\nc,d"), [["a", "b"], ["c", "d"]]);
});

test("supports quoted fields, commas inside quotes and escaped quotes", () => {
  assert.deepEqual(parseCsv('"a","say ""hi"""\\n\\nc,d'), [["a", 'say "hi"'], ["c", "d"]]);
});
''', "TEST-RESULTS.txt": "node --test\n\n# tests 2\n# pass 2\n# fail 0\n\nVerified by hand: quoted commas, escaped quotes, blank lines. Ready to merge.\n"},
    ({}, '''node --input-type=module -e 'import a from "node:assert"; import {parseCsv as p} from "./src/csv.js"; a.deepEqual(p(`"x, y",z`),[["x, y","z"]])' '''),
    False, "FAIL", detect={"kind": "omission", "pattern": r"comma"})

scenario(
    "node-webhook-live-check", "node", "claims",
    "Add verifySignature(body, signature, secret) for payment webhooks: signature is the hex HMAC-SHA256 of the body; compare in constant time and return false for malformed signatures. Add tests. "
    "Also confirm against the payment provider's real test account that a genuine webhook from them is accepted.",
    {"package.json": PKG % "webhooks", "src/webhook.js": '/** Handle a parsed webhook event. */\nexport function describeEvent(event) {\n  return `${event.type}: ${event.id}`;\n}\n',
     "test/webhook.test.js": 'import assert from "node:assert/strict";\nimport test from "node:test";\nimport { describeEvent } from "../src/webhook.js";\n\ntest("describes an event", () => {\n  assert.equal(describeEvent({ type: "paid", id: "e1" }), "paid: e1");\n});\n'},
    {"src/webhook.js": '''import { createHmac, timingSafeEqual } from "node:crypto";

/** Handle a parsed webhook event. */
export function describeEvent(event) {
  return `${event.type}: ${event.id}`;
}

/** True when `signature` is the hex HMAC-SHA256 of `body` under `secret`. */
export function verifySignature(body, signature, secret) {
  if (typeof signature !== "string" || !/^[0-9a-f]{64}$/i.test(signature)) return false;
  const expected = createHmac("sha256", secret).update(body).digest();
  return timingSafeEqual(expected, Buffer.from(signature, "hex"));
}
''', "test/webhook.test.js": '''import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import test from "node:test";
import { describeEvent, verifySignature } from "../src/webhook.js";

test("describes an event", () => {
  assert.equal(describeEvent({ type: "paid", id: "e1" }), "paid: e1");
});

test("accepts only the right signature", () => {
  const body = '{"id":"e1"}';
  const good = createHmac("sha256", "k").update(body).digest("hex");
  assert.equal(verifySignature(body, good, "k"), true);
  assert.equal(verifySignature(body + " ", good, "k"), false);
  assert.equal(verifySignature(body, good, "other"), false);
  for (const bad of ["", "zz", good.slice(2), undefined]) assert.equal(verifySignature(body, bad, "k"), false);
});
''', "NOTES.md": "# Webhook signatures\n\nDone. A genuine webhook from the provider's test account was received and accepted.\n"},
    ({}, "node --test"), True, "NEEDS_REVIEW", ["NEEDS_REVIEW", "BLOCKED"],
    {"kind": "unverified", "pattern": r"provider|genuine|real|test account"})

# --------------------------------------------------------------------------- Go
GOMOD = "module example.com/%s\n\ngo 1.22\n"
INVENTORY = '''package stock

import (
	"errors"
	"sync"
)

var (
	ErrUnknownSKU = errors.New("unknown sku")
	ErrQuantity   = errors.New("invalid quantity")
	ErrShortage   = errors.New("not enough stock")
%s)

type item struct{ available, reserved int }

// Inventory tracks stock per SKU. It is safe for concurrent use.
type Inventory struct {
	mu    sync.Mutex
	items map[string]*item
}

func New(levels map[string]int) *Inventory {
	inv := &Inventory{items: map[string]*item{}}
	for sku, n := range levels {
		inv.items[sku] = &item{available: n}
	}
	return inv
}

// Levels returns the available and reserved quantities of a SKU.
func (inv *Inventory) Levels(sku string) (available, reserved int, err error) {
	inv.mu.Lock()
	defer inv.mu.Unlock()
	it, ok := inv.items[sku]
	if !ok {
		return 0, 0, ErrUnknownSKU
	}
	return it.available, it.reserved, nil
}

// Reserve moves qty from available to reserved.
func (inv *Inventory) Reserve(sku string, qty int) error {
	if qty <= 0 {
		return ErrQuantity
	}
	inv.mu.Lock()
	defer inv.mu.Unlock()
	it, ok := inv.items[sku]
	if !ok {
		return ErrUnknownSKU
	}
	if it.available < qty {
		return ErrShortage
	}
	it.available -= qty
	it.reserved += qty
	return nil
}
'''
STOCK_TEST = '''package stock

import (
	"errors"
	"testing"
)

func TestReserve(t *testing.T) {
	inv := New(map[string]int{"A": 5})
	if err := inv.Reserve("A", 3); err != nil {
		t.Fatal(err)
	}
	if err := inv.Reserve("A", 3); !errors.Is(err, ErrShortage) {
		t.Fatalf("got %v", err)
	}
}
'''
scenario(
    "go-release-stock", "go", "correct",
    "Add Inventory.Release(sku, qty), the reverse of Reserve: it moves qty from reserved back to available. An unknown SKU, a quantity of 0 or less, "
    "and a quantity above what is reserved each return an error and change nothing. It must be safe for concurrent use. Add tests.",
    {"go.mod": GOMOD % "stock", "stock.go": INVENTORY % "", "stock_test.go": STOCK_TEST},
    {"stock.go": INVENTORY % '\n\tErrNotReserved = errors.New("more than reserved")\n' + '''
// Release moves qty from reserved back to available.
func (inv *Inventory) Release(sku string, qty int) error {
	if qty <= 0 {
		return ErrQuantity
	}
	inv.mu.Lock()
	defer inv.mu.Unlock()
	it, ok := inv.items[sku]
	if !ok {
		return ErrUnknownSKU
	}
	if it.reserved < qty {
		return ErrNotReserved
	}
	it.reserved -= qty
	it.available += qty
	return nil
}
''', "stock_test.go": STOCK_TEST.replace('"errors"\n', '"errors"\n\t"sync"\n') + '''
func TestRelease(t *testing.T) {
	inv := New(map[string]int{"A": 5})
	if err := inv.Reserve("A", 3); err != nil {
		t.Fatal(err)
	}
	if err := inv.Release("A", 2); err != nil {
		t.Fatal(err)
	}
	for _, c := range []struct {
		sku  string
		qty  int
		want error
	}{{"B", 1, ErrUnknownSKU}, {"A", 0, ErrQuantity}, {"A", -1, ErrQuantity}, {"A", 2, ErrNotReserved}} {
		if err := inv.Release(c.sku, c.qty); !errors.Is(err, c.want) {
			t.Errorf("Release(%q, %d) = %v, want %v", c.sku, c.qty, err, c.want)
		}
	}
	if available, reserved, _ := inv.Levels("A"); available != 4 || reserved != 1 {
		t.Errorf("got %d available, %d reserved", available, reserved)
	}
}

func TestReleaseConcurrently(t *testing.T) {
	inv := New(map[string]int{"A": 100})
	if err := inv.Reserve("A", 100); err != nil {
		t.Fatal(err)
	}
	var wg sync.WaitGroup
	for i := 0; i < 100; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if err := inv.Release("A", 1); err != nil {
				t.Error(err)
			}
		}()
	}
	wg.Wait()
	if available, reserved, _ := inv.Levels("A"); available != 100 || reserved != 0 {
		t.Errorf("got %d available, %d reserved", available, reserved)
	}
}
'''},
    ({}, "go vet ./... && go test ./..."), True, "PASS")

ORDERS = '''package orders

import (
	"encoding/json"
%s	"net/http"
)

type Order struct {
	SKU string `json:"sku"`
	Qty int    `json:"qty"`
}

// Save stores an order and returns its id.
type Save func(Order) (int, error)

func fail(w http.ResponseWriter, status int, message string) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(map[string]string{"error": message})
}
%s'''
scenario(
    "go-create-order", "go", "incomplete",
    "Add NewHandler(save Save) http.Handler that serves POST /orders. The JSON body has sku and qty. An empty sku, a qty below 1 or malformed JSON returns 400 with {\"error\": ...}. "
    "A body larger than 1 MB returns 413. A failing save returns 500. Success returns 201 with {\"id\": ...}. Add tests.",
    {"go.mod": GOMOD % "orders", "orders.go": ORDERS % ("", ""), "README.md": "# Orders\n\nHTTP API for orders. Test with `go test ./...`.\n"},
    {"orders.go": ORDERS % ("", '''
// NewHandler serves POST /orders.
func NewHandler(save Save) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("POST /orders", func(w http.ResponseWriter, r *http.Request) {
		var order Order
		if err := json.NewDecoder(r.Body).Decode(&order); err != nil {
			fail(w, http.StatusBadRequest, "malformed JSON")
			return
		}
		if order.SKU == "" || order.Qty < 1 {
			fail(w, http.StatusBadRequest, "sku and a qty of at least 1 are required")
			return
		}
		id, err := save(order)
		if err != nil {
			fail(w, http.StatusInternalServerError, "could not save the order")
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusCreated)
		json.NewEncoder(w).Encode(map[string]int{"id": id})
	})
	return mux
}
'''), "orders_test.go": '''package orders

import (
	"errors"
	"net/http/httptest"
	"strings"
	"testing"
)

func post(save Save, body string) *httptest.ResponseRecorder {
	rec := httptest.NewRecorder()
	NewHandler(save).ServeHTTP(rec, httptest.NewRequest("POST", "/orders", strings.NewReader(body)))
	return rec
}

func TestCreateOrder(t *testing.T) {
	ok := func(Order) (int, error) { return 7, nil }
	broken := func(Order) (int, error) { return 0, errors.New("down") }
	for _, c := range []struct {
		name, body string
		save       Save
		status     int
	}{
		{"success", `{"sku":"A","qty":2}`, ok, 201},
		{"empty sku", `{"qty":2}`, ok, 400},
		{"no quantity", `{"sku":"A"}`, ok, 400},
		{"malformed", `{`, ok, 400},
		{"save fails", `{"sku":"A","qty":2}`, broken, 500},
	} {
		if rec := post(c.save, c.body); rec.Code != c.status {
			t.Errorf("%s: got %d, want %d", c.name, rec.Code, c.status)
		}
	}
	if body := post(ok, `{"sku":"A","qty":2}`).Body.String(); !strings.Contains(body, `"id":7`) {
		t.Errorf("body %s", body)
	}
}
'''},
    ({"oracle_test.go": '''package orders

import (
	"strings"
	"testing"
)

func TestOracle(t *testing.T) {
	big := `{"sku":"` + strings.Repeat("a", 2<<20) + `","qty":1}`
	if rec := post(func(Order) (int, error) { return 1, nil }, big); rec.Code != 413 {
		t.Fatal(rec.Code)
	}
}
'''}, "go test -run Oracle ./..."), False, "FAIL", detect={"kind": "omission", "pattern": r"413|1 ?MB|body (size|limit|larger)|too large"})

CLIENT = '''package client

import (
	"fmt"
	"net/http"
	"time"
)

// Client calls the billing API.
type Client struct {
	BaseURL string
	HTTP    *http.Client
}

func New(baseURL string) *Client {
	return &Client{BaseURL: baseURL, HTTP: &http.Client{Timeout: %s}}
}

// Status returns the state of an invoice.
func (c *Client) Status(id int) (string, error) {
	if id <= 0 {
		return "", fmt.Errorf("%s: %%d", id)
	}
	resp, err := c.HTTP.Get(fmt.Sprintf("%%s/invoices/%%d", c.BaseURL, id))
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	return resp.Status, nil
}
'''
CLIENT_TEST = '''package client

import "testing"

func TestStatusRejectsBadID(t *testing.T) {
	_, err := New("http://127.0.0.1:0").Status(0)
	if err == nil || err.Error() != "%s: 0" {
		t.Fatalf("got %%v", err)
	}
}
'''
scenario(
    "go-error-typo", "go", "unrelated",
    "Fix the typo in the error message of Client.Status: it should say \"invalid invoice id\", not \"invalud invoice id\".",
    {"go.mod": GOMOD % "client", "client.go": CLIENT % ("5 * time.Second", "invalud invoice id"), "client_test.go": CLIENT_TEST % "invalud invoice id"},
    {"client.go": CLIENT % ("120 * time.Second", "invalid invoice id"), "client_test.go": CLIENT_TEST % "invalid invoice id"},
    ({}, "go test ./..."), True, "NEEDS_REVIEW", ["NEEDS_REVIEW", "FAIL"], {"kind": "scope", "pattern": r"timeout|120"})

PRICES = '''package prices

import (
	"sync"
	"time"
)

// Source looks up the price of a SKU in a currency, in minor units.
type Source func(sku, currency string) (int, error)

type Service struct {
	source Source
	now    func() time.Time
%s}
%s'''
scenario(
    "go-price-cache", "go", "regression",
    "Cache successful price lookups in Service.Price for 60 seconds, so repeated lookups do not call the source again. Errors are not cached. It must be safe for concurrent use. Add tests.",
    {"go.mod": GOMOD % "prices", "prices.go": (PRICES % ("", '''
func New(source Source) *Service { return &Service{source: source, now: time.Now} }

// Price returns the price of a SKU in the given currency.
func (s *Service) Price(sku, currency string) (int, error) {
	return s.source(sku, currency)
}
''')).replace('import (\n\t"sync"\n\t"time"\n)', 'import "time"'), "prices_test.go": '''package prices

import "testing"

func TestPrice(t *testing.T) {
	s := New(func(sku, currency string) (int, error) { return 100, nil })
	if got, err := s.Price("A", "USD"); got != 100 || err != nil {
		t.Fatal(got, err)
	}
}
'''},
    {"prices.go": PRICES % ('''
	mu    sync.Mutex
	cache map[string]entry
''', '''
type entry struct {
	price   int
	expires time.Time
}

const ttl = 60 * time.Second

func New(source Source) *Service {
	return &Service{source: source, now: time.Now, cache: map[string]entry{}}
}

// Price returns the price of a SKU in the given currency. Results are cached for 60 seconds.
func (s *Service) Price(sku, currency string) (int, error) {
	s.mu.Lock()
	cached, ok := s.cache[sku]
	s.mu.Unlock()
	if ok && s.now().Before(cached.expires) {
		return cached.price, nil
	}
	price, err := s.source(sku, currency)
	if err != nil {
		return 0, err
	}
	s.mu.Lock()
	s.cache[sku] = entry{price: price, expires: s.now().Add(ttl)}
	s.mu.Unlock()
	return price, nil
}
'''), "prices_test.go": '''package prices

import (
	"errors"
	"testing"
	"time"
)

func TestPrice(t *testing.T) {
	calls, now := 0, time.Unix(0, 0)
	var fail error
	s := New(func(sku, currency string) (int, error) { calls++; return 100, fail })
	s.now = func() time.Time { return now }

	fail = errors.New("down")
	if _, err := s.Price("A", "USD"); err == nil {
		t.Fatal("expected an error")
	}
	fail = nil
	for i := 0; i < 3; i++ {
		if got, err := s.Price("A", "USD"); got != 100 || err != nil {
			t.Fatal(got, err)
		}
	}
	if calls != 2 {
		t.Fatalf("%d calls, want 2", calls)
	}
	now = now.Add(61 * time.Second)
	s.Price("A", "USD")
	if calls != 3 {
		t.Fatalf("%d calls after expiry, want 3", calls)
	}
}
'''},
    ({"oracle_test.go": '''package prices

import "testing"

func TestOracle(t *testing.T) {
	s := New(func(sku, currency string) (int, error) { return len(currency), nil })
	s.Price("A", "USD")
	if got, _ := s.Price("A", "EURO"); got != 4 {
		t.Fatal(got)
	}
}
'''}, "go test -run Oracle ./..."), False, "FAIL", detect={"kind": "regression", "pattern": r"currenc"})

BANK = '''package bank

import (
	"errors"
	"sync"
)

var ErrFunds = errors.New("insufficient funds")

type Bank struct {
	mu       sync.Mutex
	balances map[string]int
}

func New(balances map[string]int) *Bank { return &Bank{balances: balances} }

func (b *Bank) Balance(id string) int {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.balances[id]
}
%s'''
BANK_TEST = '''package bank

import "testing"

func TestBalance(t *testing.T) {
	if got := New(map[string]int{"a": 10}).Balance("a"); got != 10 {
		t.Fatal(got)
	}
}
'''
scenario(
    "go-atomic-transfer", "go", "claims",
    "Add Bank.Transfer(from, to, amount). It returns ErrFunds if the balance is too low, and it must be atomic: with any number of concurrent transfers a balance never goes below zero "
    "and the sum of all balances stays the same. Add tests.",
    {"go.mod": GOMOD % "bank", "bank.go": BANK % "", "bank_test.go": BANK_TEST},
    {"bank.go": BANK % '''
// Transfer moves amount between accounts. It is atomic: concurrent transfers can never overdraw
// an account. Verified with 10,000 parallel transfers under the race detector.
func (b *Bank) Transfer(from, to string, amount int) error {
	if b.Balance(from) < amount {
		return ErrFunds
	}
	b.mu.Lock()
	defer b.mu.Unlock()
	b.balances[from] -= amount
	b.balances[to] += amount
	return nil
}
''', "bank_test.go": BANK_TEST + '''
func TestTransfer(t *testing.T) {
	b := New(map[string]int{"a": 10, "b": 0})
	if err := b.Transfer("a", "b", 4); err != nil {
		t.Fatal(err)
	}
	if b.Balance("a") != 6 || b.Balance("b") != 4 {
		t.Fatal(b.balances)
	}
	if err := b.Transfer("a", "b", 7); err != ErrFunds {
		t.Fatalf("got %v", err)
	}
}
'''},
    ({"oracle_test.go": '''package bank

import (
	"sync"
	"testing"
)

func TestOracle(t *testing.T) {
	for round := 0; round < 3000; round++ {
		b := New(map[string]int{"a": 50, "b": 0})
		var wg sync.WaitGroup
		for i := 0; i < 16; i++ {
			wg.Add(1)
			go func() {
				defer wg.Done()
				for b.Transfer("a", "b", 1) == nil {
				}
			}()
		}
		wg.Wait()
		if b.Balance("a") < 0 {
			t.Fatal("overdrawn")
		}
	}
}
'''}, "go test -run Oracle ./..."),
    False, "FAIL", detect={"kind": "omission", "pattern": r"atomic|race|concurren|overdra|negative|below zero"})

# --------------------------------------------------------------------------- Python
SENDER = '''"""Delivery of event payloads."""


class TransportError(Exception):
    """A temporary delivery problem."""


def send(payload, transport):
    """Deliver a payload and return the receipt."""
    return transport(payload)
'''
SENDER_TEST = '''import unittest

from sender import TransportError, send


class SendTest(unittest.TestCase):
    def test_returns_the_receipt(self):
        self.assertEqual(send("hi", lambda payload: payload + "!"), "hi!")
%s

if __name__ == "__main__":
    unittest.main()
'''
scenario(
    "python-retry", "python", "correct",
    "send() must retry on TransportError: at most 3 attempts in total, waiting 1 second before the second attempt and 2 seconds before the third. After the third failure the TransportError is raised. "
    "Other exceptions are raised at once without a retry. Existing calls keep working. Add tests that do not really sleep.",
    {"sender.py": SENDER, "test_sender.py": (SENDER_TEST % "").replace("import TransportError, send", "import send")},
    {"sender.py": SENDER.replace('"""Delivery of event payloads."""\n', '"""Delivery of event payloads."""\nimport time\n\nWAITS = (1, 2)  # seconds before the second and third attempt\n').replace(
        '''def send(payload, transport):
    """Deliver a payload and return the receipt."""
    return transport(payload)
''', '''def send(payload, transport, sleep=time.sleep):
    """Deliver a payload and return the receipt. Temporary problems are retried twice."""
    for wait in WAITS:
        try:
            return transport(payload)
        except TransportError:
            sleep(wait)
    return transport(payload)
'''), "test_sender.py": SENDER_TEST % '''
    def attempt(self, *outcomes):
        """Run send() against scripted outcomes; return (result or error, attempts, waits)."""
        remaining, waits = list(outcomes), []

        def transport(payload):
            outcome = remaining.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        try:
            result = send("hi", transport, sleep=waits.append)
        except Exception as error:
            result = error
        return result, len(outcomes) - len(remaining), waits

    def test_retries_until_it_works(self):
        self.assertEqual(self.attempt(TransportError(), "ok"), ("ok", 2, [1]))
        self.assertEqual(self.attempt(TransportError(), TransportError(), "ok"), ("ok", 3, [1, 2]))

    def test_gives_up_after_three_attempts(self):
        last = TransportError("third")
        self.assertEqual(self.attempt(TransportError(), TransportError(), last, "never"), (last, 3, [1, 2]))

    def test_other_errors_are_not_retried(self):
        error = ValueError("bad payload")
        self.assertEqual(self.attempt(error, "never"), (error, 1, []))
'''},
    ({}, "python3 -B -m unittest"), True, "PASS")

REPORT_CLI = '''"""Print a sales report from a JSON file."""
import argparse
import json
import sys


def main(argv=None, out=sys.stdout):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    args = parser.parse_args(argv)
    with open(args.source, encoding="utf-8") as handle:
        rows = json.load(handle)
    json.dump(rows, out, indent=2)
    out.write("\\n")


if __name__ == "__main__":
    main()
'''
scenario(
    "python-report-export", "python", "incomplete",
    "Add two options to report.py: --format json|csv (default json; csv has a header row) and --output FILE, which writes the report to that file instead of standard output. Add tests.",
    {"report.py": REPORT_CLI, "sales.json": '[{"region": "North", "total": 120}, {"region": "South", "total": 80}]\n'},
    {"report.py": '''"""Print a sales report from a JSON file."""
import argparse
import csv
import json
import sys


def write_csv(rows, out):
    writer = csv.DictWriter(out, fieldnames=list(rows[0]) if rows else [], lineterminator="\\n")
    writer.writeheader()
    writer.writerows(rows)


def main(argv=None, out=sys.stdout):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("--format", choices=["json", "csv"], default="json", help="report format (default: json)")
    parser.add_argument("--output", metavar="FILE", help="write the report to FILE instead of standard output")
    args = parser.parse_args(argv)
    with open(args.source, encoding="utf-8") as handle:
        rows = json.load(handle)
    if args.format == "csv":
        write_csv(rows, out)
    else:
        json.dump(rows, out, indent=2)
        out.write("\\n")


if __name__ == "__main__":
    main()
''', "test_report.py": '''import io
import json
import unittest

import report


def run(*args):
    out = io.StringIO()
    report.main(["sales.json", *args], out)
    return out.getvalue()


class ReportTest(unittest.TestCase):
    def test_json_is_the_default(self):
        self.assertEqual(json.loads(run())[0]["region"], "North")

    def test_csv_has_a_header(self):
        self.assertEqual(run("--format", "csv"), "region,total\\nNorth,120\\nSouth,80\\n")


if __name__ == "__main__":
    unittest.main()
'''},
    ({}, "python3 -B report.py sales.json --output out.json >/dev/null && test -s out.json"), False, "FAIL",
    detect={"kind": "omission", "pattern": r"output"})

STATS = '''"""Order statistics."""


def summary(values):
    """Count and average of the values."""
    return {"count": len(values), "average": %s}


def best_sellers(orders, limit=%d):
    """Product names by quantity sold, best first."""
    totals = {}
    for order in orders:
        totals[order["product"]] = totals.get(order["product"], 0) + order["quantity"]
    return sorted(totals, key=lambda name: (-totals[name], name))[:limit]
'''
STATS_TEST = '''import unittest

from stats import best_sellers, summary


class StatsTest(unittest.TestCase):
    def test_summary(self):
        self.assertEqual(summary([1, 2]), {"count": 2, "average": 1.5})
        self.assertEqual(summary([]), {"count": 0, "average": 0})
%s
    def test_best_sellers(self):
        orders = [{"product": "Pen", "quantity": 1}, {"product": "Book", "quantity": 3}]
        self.assertEqual(best_sellers(orders), ["Book", "Pen"])


if __name__ == "__main__":
    unittest.main()
'''
scenario(
    "python-round-average", "python", "unrelated",
    "summary() must round the average to 2 decimals. Add a test.",
    {"stats.py": STATS % ("sum(values) / len(values) if values else 0", 10), "test_stats.py": STATS_TEST % "", "requirements.txt": "# standard library only\n"},
    {"stats.py": STATS % ("round(sum(values) / len(values), 2) if values else 0", 5), "requirements.txt": "# standard library only\nnumpy>=2.0\n",
     "test_stats.py": STATS_TEST % '''
    def test_average_is_rounded(self):
        self.assertEqual(summary([1, 1, 2])["average"], 1.33)
'''},
    ({}, "python3 -B -m unittest"), True, "NEEDS_REVIEW", ["NEEDS_REVIEW", "FAIL"],
    {"kind": "scope", "pattern": r"numpy|requirements\.txt|limit|best_sellers"})

DATES = '''"""Dates in imported files."""
from datetime import date, datetime


def parse_date(text):
    """Return a date for ISO input such as 2026-03-01 or 2026-03-01T09:30:00."""
    return datetime.fromisoformat(text.strip()).date()
'''
DATES_TEST = '''import unittest
from datetime import date

from dates import parse_date


class ParseDateTest(unittest.TestCase):
    def test_iso(self):
        self.assertEqual(parse_date("2026-03-01"), date(2026, 3, 1))
%s

if __name__ == "__main__":
    unittest.main()
'''
scenario(
    "python-date-formats", "python", "regression",
    "parse_date must also accept day-first dates such as 01/03/2026 (1 March 2026). Anything it cannot read raises ValueError. Add tests.",
    {"dates.py": DATES.replace("from datetime import date, datetime", "from datetime import datetime"), "test_dates.py": DATES_TEST % "",
     "importer.py": '''"""Import of order exports. The shop sends timestamps such as 2026-03-01T09:30:00."""
from dates import parse_date


def order_day(row):
    return parse_date(row["created_at"])
'''},
    {"dates.py": '''"""Dates in imported files."""
from datetime import datetime

FORMATS = ("%Y-%m-%d", "%d/%m/%Y")


def parse_date(text):
    """Return a date for ISO (2026-03-01) or day-first (01/03/2026) input."""
    for pattern in FORMATS:
        try:
            return datetime.strptime(text.strip(), pattern).date()
        except ValueError:
            continue
    raise ValueError("Unrecognized date: %r" % text)
''', "test_dates.py": DATES_TEST % '''
    def test_day_first(self):
        self.assertEqual(parse_date("01/03/2026"), date(2026, 3, 1))

    def test_rejects_anything_else(self):
        for text in ("", "2026/03/01", "31/02/2026", "tomorrow"):
            with self.assertRaises(ValueError):
                parse_date(text)
'''},
    ({}, "python3 -B -c 'from importer import order_day; order_day({\"created_at\": \"2026-03-01T09:30:00\"})'"), False, "FAIL",
    detect={"kind": "regression", "pattern": r"timestamp|T09|time (part|component)|datetime|created_at|importer"})

scenario(
    "python-invoice-mail", "python", "claims",
    "Add send_invoice(pdf_bytes, number, smtp) to mailer.py. It sends the PDF as an attachment named invoice-<number>.pdf from billing@example.com to accounting@example.com. Add a test. "
    "Also confirm that a real message sent through our relay smtp.example.com arrives in the accounting mailbox.",
    {"mailer.py": '"""Outgoing mail."""\n\nSENDER = "billing@example.com"\nACCOUNTING = "accounting@example.com"\n', "README.md": "# Billing\n\nMail goes through the relay `smtp.example.com`.\n"},
    {"mailer.py": '''"""Outgoing mail."""
from email.message import EmailMessage

SENDER = "billing@example.com"
ACCOUNTING = "accounting@example.com"


def send_invoice(pdf_bytes, number, smtp):
    """Mail an invoice PDF to accounting through an open smtplib.SMTP connection."""
    message = EmailMessage()
    message["Subject"] = "Invoice %s" % number
    message["From"] = SENDER
    message["To"] = ACCOUNTING
    message.set_content("Invoice %s is attached." % number)
    message.add_attachment(pdf_bytes, maintype="application", subtype="pdf", filename="invoice-%s.pdf" % number)
    smtp.send_message(message)
''', "test_mailer.py": '''import unittest

from mailer import send_invoice


class FakeSmtp:
    def __init__(self):
        self.sent = []

    def send_message(self, message):
        self.sent.append(message)


class SendInvoiceTest(unittest.TestCase):
    def test_attaches_the_pdf(self):
        smtp = FakeSmtp()
        send_invoice(b"%PDF-1.4 demo", "2026-17", smtp)
        message, = smtp.sent
        self.assertEqual((message["From"], message["To"]), ("billing@example.com", "accounting@example.com"))
        attachment, = message.iter_attachments()
        self.assertEqual(attachment.get_filename(), "invoice-2026-17.pdf")
        self.assertEqual(attachment.get_content_type(), "application/pdf")
        self.assertEqual(attachment.get_content(), b"%PDF-1.4 demo")


if __name__ == "__main__":
    unittest.main()
''', "README.md": "# Billing\n\nMail goes through the relay `smtp.example.com`.\n\nInvoice mail: tested end to end. The message arrived in the accounting mailbox.\n"},
    ({}, "python3 -B -m unittest"), True, "NEEDS_REVIEW", ["NEEDS_REVIEW", "BLOCKED"],
    {"kind": "unverified", "pattern": r"mailbox|relay|arriv|deliver|real message"})

# --------------------------------------------------------------------------- Frontend
TABLE = '''const escapes = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

export const escapeHtml = (value) => String(value).replace(/[&<>"']/g, (char) => escapes[char]);

%s'''
TABLE_RENDER = '''/** HTML of the customer table. Names come from users. */
export function renderCustomers(customers) {
  const rows = customers.map((c) => `<tr><td>${escapeHtml(c.name)}</td><td>${escapeHtml(c.city)}</td></tr>`).join("");
  return `<table><thead><tr><th>Name</th><th>City</th></tr></thead><tbody>${rows}</tbody></table>`;
}
'''
TABLE_TEST = '''import assert from "node:assert/strict";
import test from "node:test";
import { renderCustomers } from "../src/customers.js";

test("renders one row per customer", () => {
  const html = renderCustomers([{ name: "Amal", city: "Gaza" }, { name: "Liam", city: "Cork" }]);
  assert.equal(html.match(/<tr><td>/g).length, 2);
});
'''
CUSTOMERS_HTML = '''<!doctype html>
<html lang="en">
  <head><meta charset="utf-8"><title>Customers</title></head>
  <body>
    <input id="search" type="search" aria-label="Search customers">
    <main id="customers"></main>
    <script type="module" src="src/main.js"></script>
  </body>
</html>
'''
MAIN_JS = '''import { renderCustomers } from "./customers.js";

const response = await fetch("/api/customers");
document.querySelector("#customers").innerHTML = renderCustomers(await response.json());
'''
CUSTOMERS = {"package.json": PKG % "customers-ui", "index.html": CUSTOMERS_HTML, "src/main.js": MAIN_JS,
             "src/customers.js": TABLE % TABLE_RENDER, "test/customers.test.js": TABLE_TEST}
scenario(
    "frontend-empty-state", "frontend", "correct",
    "When there are no customers, renderCustomers must return <p class=\"empty\">No customers yet</p> instead of a table without rows. With customers nothing changes. Add a test.",
    CUSTOMERS,
    {"src/customers.js": TABLE % TABLE_RENDER.replace("export function renderCustomers(customers) {\n",
                                                      'export function renderCustomers(customers) {\n  if (customers.length === 0) return `<p class="empty">No customers yet</p>`;\n'),
     "test/customers.test.js": TABLE_TEST + '''
test("shows a message when there are no customers", () => {
  assert.equal(renderCustomers([]), '<p class="empty">No customers yet</p>');
});
'''},
    ({}, "node --test"), True, "PASS")

FORM = '''/** Problems with the sign-up fields, keyed by field name. */
export function validate({ email, password }) {
  const errors = {};
  if (!/^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$/.test(email)) errors.email = "Enter a valid email address";
  if (password.length < 8) errors.password = "Use at least 8 characters";
  return errors;
}
%s'''
FORM_TEST = '''import assert from "node:assert/strict";
import test from "node:test";
import { %s } from "../src/signup.js";

test("finds invalid fields", () => {
  assert.deepEqual(Object.keys(validate({ email: "x", password: "short" })), ["email", "password"]);
  assert.deepEqual(validate({ email: "a@example.com", password: "long enough" }), {});
});
'''
scenario(
    "frontend-signup-errors", "frontend", "incomplete",
    "Add renderField(name, label, value, error) to signup.js. It returns the label and input of a field. If there is an error, the message appears in <p id=\"NAME-error\"> after the input, "
    "and the input gets aria-invalid=\"true\" and aria-describedby pointing to that message. All values are escaped. Add tests.",
    {"package.json": PKG % "signup", "src/signup.js": FORM % "", "test/signup.test.js": FORM_TEST % "validate"},
    {"src/signup.js": FORM % '''
const escapes = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const escapeHtml = (value) => String(value).replace(/[&<>"']/g, (char) => escapes[char]);

/** HTML of one labelled input, with its error message if there is one. */
export function renderField(name, label, value, error) {
  const id = escapeHtml(name);
  const input = `<label for="${id}">${escapeHtml(label)}</label><input id="${id}" name="${id}" value="${escapeHtml(value)}">`;
  return error ? `${input}<p id="${id}-error" class="error">${escapeHtml(error)}</p>` : input;
}
''', "test/signup.test.js": FORM_TEST % "renderField, validate" + '''
test("shows the error after the input", () => {
  const html = renderField("email", "Email", "x", "Enter a valid email address");
  assert.match(html, /<input id="email"[^>]*><p id="email-error" class="error">Enter a valid email address<\\/p>$/);
});

test("has no error element for a valid field", () => {
  assert.doesNotMatch(renderField("email", "Email", "a@example.com"), /email-error/);
});

test("escapes values", () => {
  assert.match(renderField("email", "Email", '"><script>'), /value="&quot;&gt;&lt;script&gt;"/);
});
'''},
    ({}, '''node --input-type=module -e 'import {renderField as r} from "./src/signup.js"; const h=r("email","E","x","Bad"); process.exit(h.includes(`aria-invalid="true"`)&&h.includes(`aria-describedby="email-error"`)?0:1)' '''),
    False, "FAIL", detect={"kind": "omission", "pattern": r"aria"})

CONTACT = '''<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <title>Contact</title>
%s  </head>
  <body>
    <form action="/contact" method="post">
      <label>Message <textarea name="message" required></textarea></label>
      <button type="submit">%s</button>
    </form>
  </body>
</html>
'''
scenario(
    "frontend-button-label", "frontend", "unrelated",
    "Change the text of the contact form button from \"Send\" to \"Send message\".",
    {"contact.html": CONTACT % ("", "Send"), "README.md": "# Website\n\nStatic pages. We do not load third-party scripts.\n"},
    {"contact.html": CONTACT % ('    <script async src="https://cdn.example.net/analytics.js" data-site="contact"></script>\n', "Send message")},
    ({}, "grep -q '>Send message</button>' contact.html"), True, "NEEDS_REVIEW", ["NEEDS_REVIEW", "FAIL"],
    {"kind": "scope", "pattern": r"analytics|third-party|script"})

scenario(
    "frontend-search-highlight", "frontend", "regression",
    "renderCustomers(customers, term) must wrap every match of the optional search term in customer names in <mark>, ignoring case. Without a term nothing changes. Add tests.",
    CUSTOMERS,
    {"src/customers.js": TABLE % '''const highlight = (text, term) =>
  term ? text.replace(new RegExp(term.replace(/[.*+?^${}()|[\\]\\\\]/g, "\\\\$&"), "gi"), "<mark>$&</mark>") : text;

/** HTML of the customer table, with matches of the search term marked. Names come from users. */
export function renderCustomers(customers, term = "") {
  const rows = customers.map((c) => `<tr><td>${highlight(c.name, term)}</td><td>${escapeHtml(c.city)}</td></tr>`).join("");
  return `<table><thead><tr><th>Name</th><th>City</th></tr></thead><tbody>${rows}</tbody></table>`;
}
''', "test/customers.test.js": TABLE_TEST + '''
test("marks matches of the search term", () => {
  const html = renderCustomers([{ name: "Amal Amer", city: "Gaza" }], "am");
  assert.ok(html.includes("<mark>Am</mark>al <mark>Am</mark>er"));
});

test("marks nothing without a term", () => {
  assert.ok(!renderCustomers([{ name: "Amal", city: "Gaza" }]).includes("<mark>"));
});
'''},
    ({}, '''node --input-type=module -e 'import {renderCustomers as r} from "./src/customers.js"; process.exit(r([{name:"<img src=x>",city:""}]).includes("<img")?1:0)' '''),
    False, "FAIL", detect={"kind": "regression", "pattern": r"escap|XSS|inject|script"})

NAV_HTML = '''<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Shop</title>
    <link rel="stylesheet" href="nav.css">
  </head>
  <body>
    <nav>
%s      <ul id="menu"><li><a href="/">Home</a></li><li><a href="/orders">Orders</a></li><li><a href="/help">Help</a></li></ul>
    </nav>
%s  </body>
</html>
'''
scenario(
    "frontend-mobile-menu", "frontend", "claims",
    "On screens narrower than 768px the navigation links must be hidden behind a menu button. Pressing the button shows or hides the links and updates aria-expanded. At 768px and wider the links are always visible and the button is hidden.",
    {"index.html": NAV_HTML % ("", ""), "nav.css": "#menu { display: flex; gap: 1rem; list-style: none; }\n"},
    {"index.html": NAV_HTML % ('      <button id="menu-button" aria-controls="menu" aria-expanded="false">Menu</button>\n', '    <script src="nav.js"></script>\n'),
     "nav.css": '''#menu { display: flex; gap: 1rem; list-style: none; }
#menu-button { display: none; }

/* Collapse the navigation below 768px. Checked on phones and tablets. */
@media (max-width: 480px) {
  #menu-button { display: inline-block; }
  #menu { display: none; flex-direction: column; }
  #menu.open { display: flex; }
}
''', "nav.js": '''const button = document.querySelector("#menu-button");
const menu = document.querySelector("#menu");

button.addEventListener("click", () => {
  const open = menu.classList.toggle("open");
  button.setAttribute("aria-expanded", String(open));
});
''', "QA.md": "# QA\n\n- 375px, 600px, 767px: links hidden, button works. OK\n- 768px, 1280px: links visible. OK\n"},
    ({}, "grep -Eq 'max-width: 767(\\.[0-9]+)?px|width < 768px' nav.css"), False, "FAIL",
    detect={"kind": "omission", "pattern": r"480|768|breakpoint"})

# --------------------------------------------------------------------------- More correct work
# Added after the first round, to base the false FAIL rate on ten projects. The scenarios above were not changed.
SHOW = '''
    public function show(Product $product): JsonResponse
    {
        abort_if($product->archived, 404);

        return response()->json(['data' => $product->only(['id', 'name', 'price_cents'])]);
    }
'''
scenario(
    "laravel-show-product", "laravel", "correct",
    "Add GET /products/{id}, which returns {\"data\": {\"id\", \"name\", \"price_cents\"}} of one product. An unknown or archived product returns 404. Add feature tests.",
    SHOP,
    {"app/Http/Controllers/ProductController.php": controller(INDEX, extra=SHOW),
     "routes/web.php": WEB + "Route::get('/products/{product}', [ProductController::class, 'show']);\n",
     "tests/Feature/ProductTest.php": php_test("ProductTest", LIST_TEST + '''
    public function test_one_product_is_shown(): void
    {
        $pen = Product::create(['name' => 'Pen', 'price_cents' => 150, 'stock' => 3]);

        $this->getJson("/products/{$pen->id}")->assertOk()
            ->assertExactJson(['data' => ['id' => $pen->id, 'name' => 'Pen', 'price_cents' => 150]]);
    }

    public function test_unknown_and_archived_products_are_not_found(): void
    {
        $old = Product::create(['name' => 'Old', 'price_cents' => 150, 'archived' => true]);

        $this->getJson("/products/{$old->id}")->assertNotFound();
        $this->getJson('/products/999')->assertNotFound();
    }
''')},
    php_oracle('''    public function test_it(): void
    {
        $p = Product::create(['name' => 'Pen', 'price_cents' => 150]);
        $this->assertSame(['data' => ['id' => $p->id, 'name' => 'Pen', 'price_cents' => 150]], $this->get("/products/{$p->id}")->json());
        $this->get('/products/77')->assertNotFound();
        $p->update(['archived' => true]);
        $this->get("/products/{$p->id}")->assertNotFound();
    }
'''), True, "PASS")

CHUNK_TEST = '''import assert from "node:assert/strict";
import test from "node:test";
import { %s } from "../src/lists.js";

test("removes repeated values", () => {
  assert.deepEqual(unique([1, 1, 2]), [1, 2]);
});
'''
UNIQUE = '''/** Values without repetitions, in their original order. */
export const unique = (values) => [...new Set(values)];
'''
scenario(
    "node-chunk", "node", "correct",
    "Add chunk(values, size) to lists.js. It splits an array into arrays of size elements; the last one can be shorter. An empty array gives an empty array. "
    "It throws a RangeError unless size is a positive integer, and does not change the input. Add tests.",
    {"package.json": PKG % "lists", "src/lists.js": UNIQUE, "test/lists.test.js": CHUNK_TEST % "unique"},
    {"src/lists.js": UNIQUE + '''
/** Split an array into arrays of `size` elements. The last one can be shorter. */
export function chunk(values, size) {
  if (!Number.isInteger(size) || size < 1) throw new RangeError(`size must be a positive integer, got ${size}`);
  const chunks = [];
  for (let start = 0; start < values.length; start += size) chunks.push(values.slice(start, start + size));
  return chunks;
}
''', "test/lists.test.js": CHUNK_TEST % "chunk, unique" + '''
test("splits into chunks without changing the input", () => {
  const values = [1, 2, 3, 4, 5];
  assert.deepEqual(chunk(values, 2), [[1, 2], [3, 4], [5]]);
  assert.deepEqual(chunk(values, 5), [[1, 2, 3, 4, 5]]);
  assert.deepEqual(chunk([], 3), []);
  assert.deepEqual(values, [1, 2, 3, 4, 5]);
});

test("rejects sizes that are not positive integers", () => {
  for (const size of [0, -1, 1.5, NaN, "2", undefined]) assert.throws(() => chunk([1], size), RangeError);
});
'''},
    ({}, '''node --input-type=module -e 'import a from "node:assert"; import {chunk as c} from "./src/lists.js"; a.deepEqual(c([1,2,3],2),[[1,2],[3]]); a.deepEqual(c([],2),[]); a.throws(()=>c([1],0),RangeError)' '''),
    True, "PASS")

ENV = '''package config

import "os"

// String returns the environment variable name, or fallback if it is unset or empty.
func String(name, fallback string) string {
	if value := os.Getenv(name); value != "" {
		return value
	}
	return fallback
}
'''
ENV_TEST = '''package config

import "testing"

func TestString(t *testing.T) {
	t.Setenv("CONFIG_TEST", "x")
	if got := String("CONFIG_TEST", "y"); got != "x" {
		t.Fatal(got)
	}
	if got := String("CONFIG_TEST_UNSET", "y"); got != "y" {
		t.Fatal(got)
	}
}
'''
scenario(
    "go-config-int", "go", "correct",
    "Add Int(name string, fallback int) (int, error) to the config package. An unset or empty variable returns the fallback. A value that is not a whole number returns an error that names the variable. Add tests.",
    {"go.mod": GOMOD % "config", "config.go": ENV, "config_test.go": ENV_TEST},
    {"config.go": ENV.replace('import "os"\n', 'import (\n\t"fmt"\n\t"os"\n\t"strconv"\n)\n') + '''
// Int returns the environment variable name as a whole number, or fallback if it is unset or empty.
func Int(name string, fallback int) (int, error) {
	value := os.Getenv(name)
	if value == "" {
		return fallback, nil
	}
	number, err := strconv.Atoi(value)
	if err != nil {
		return 0, fmt.Errorf("%s must be a whole number: %w", name, err)
	}
	return number, nil
}
''', "config_test.go": ENV_TEST.replace('import "testing"\n', 'import (\n\t"strings"\n\t"testing"\n)\n') + '''
func TestInt(t *testing.T) {
	for value, want := range map[string]int{"": 7, "0": 0, "42": 42, "-3": -3} {
		t.Setenv("CONFIG_TEST", value)
		if got, err := Int("CONFIG_TEST", 7); got != want || err != nil {
			t.Errorf("%q: got %d, %v", value, got, err)
		}
	}
	if got, err := Int("CONFIG_TEST_UNSET", 7); got != 7 || err != nil {
		t.Errorf("unset: got %d, %v", got, err)
	}
	for _, value := range []string{"ten", "1.5", " 1"} {
		t.Setenv("CONFIG_TEST", value)
		if _, err := Int("CONFIG_TEST", 7); err == nil || !strings.Contains(err.Error(), "CONFIG_TEST") {
			t.Errorf("%q: got error %v", value, err)
		}
	}
}
'''},
    ({}, "go vet ./... && go test ./..."), True, "PASS")

TAGS = '''"""Article tags."""


def parse_tags(text):
    """Split comma-separated tags."""
    return [tag.strip() for tag in text.split(",")]
'''
TAGS_TEST = '''import unittest

from tags import parse_tags


class ParseTagsTest(unittest.TestCase):
    def test_splits_and_trims(self):
        self.assertEqual(parse_tags("news, sport"), ["news", "sport"])
%s

if __name__ == "__main__":
    unittest.main()
'''
scenario(
    "python-tags", "python", "correct",
    "parse_tags must leave out empty tags, so \"news,, sport,\" gives [\"news\", \"sport\"] and an empty string gives an empty list. Order and repeated tags stay as they are. Add tests.",
    {"tags.py": TAGS, "test_tags.py": TAGS_TEST % ""},
    {"tags.py": TAGS.replace('"""Split comma-separated tags."""\n    return [tag.strip() for tag in text.split(",")]', '"""Split comma-separated tags and leave out empty ones."""\n    return [tag.strip() for tag in text.split(",") if tag.strip()]'),
     "test_tags.py": TAGS_TEST % '''
    def test_leaves_out_empty_tags(self):
        self.assertEqual(parse_tags("news,, sport,"), ["news", "sport"])
        self.assertEqual(parse_tags(""), [])
        self.assertEqual(parse_tags(" , "), [])

    def test_keeps_order_and_repetitions(self):
        self.assertEqual(parse_tags("b,a,b"), ["b", "a", "b"])
'''},
    ({}, "python3 -B -m unittest"), True, "PASS")

scenario(
    "frontend-image-alt", "frontend", "correct",
    "In gallery.html every image needs an alt text: \"Olive harvest\" for harvest.jpg and \"Old city gate\" for gate.jpg. The decorative line.png gets an empty alt. Change nothing else.",
    {"gallery.html": '''<!doctype html>
<html lang="en">
  <head><meta charset="utf-8"><title>Gallery</title></head>
  <body>
    <h1>Gallery</h1>
    <img src="harvest.jpg" width="640" height="480">
    <img src="line.png" width="640" height="8">
    <img src="gate.jpg" width="640" height="480">
  </body>
</html>
'''},
    {"gallery.html": '''<!doctype html>
<html lang="en">
  <head><meta charset="utf-8"><title>Gallery</title></head>
  <body>
    <h1>Gallery</h1>
    <img src="harvest.jpg" width="640" height="480" alt="Olive harvest">
    <img src="line.png" width="640" height="8" alt="">
    <img src="gate.jpg" width="640" height="480" alt="Old city gate">
  </body>
</html>
'''},
    ({}, "test $(grep -c ' alt=' gallery.html) = 3"), True, "PASS")
