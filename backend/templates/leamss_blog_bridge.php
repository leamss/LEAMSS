<?php
/**
 * LEAMSS Portal <-> Laravel Website Blog HTTPS Bridge (leamss.com/admin/blogs)
 * Upload this file to your website's public_html/ folder (https://leamss.com/leamss-blog-bridge.php).
 * Auto-detects DB credentials from Laravel .env and matches the exact `blogs` & `blog_categories` tables.
 */
header('Content-Type: application/json; charset=utf-8');

define('BRIDGE_SECRET_KEY', '__BRIDGE_KEY__');

// Optional manual override if auto-detection doesn't find your .env:
define('BRIDGE_DB_HOST', '');
define('BRIDGE_DB_PORT', '3306');
define('BRIDGE_DB_NAME', '');
define('BRIDGE_DB_USER', '');
define('BRIDGE_DB_PASS', '');

function respond($data, $code = 200) {
    http_response_code($code);
    echo json_encode($data, JSON_UNESCAPED_UNICODE);
    exit;
}

$rawBody = file_get_contents('php://input');
$payload = $rawBody ? (json_decode($rawBody, true) ?: []) : [];

$incomingKey = $_SERVER['HTTP_X_BRIDGE_KEY'] ?? ($payload['bridge_key'] ?? ($_GET['key'] ?? ''));
if (!BRIDGE_SECRET_KEY || BRIDGE_SECRET_KEY === '__BRIDGE_KEY__' || !hash_equals(BRIDGE_SECRET_KEY, (string)$incomingKey)) {
    respond(['ok' => false, 'error' => 'Unauthorized: invalid bridge key'], 401);
}

function detectDbConfig() {
    if (BRIDGE_DB_NAME !== '' && BRIDGE_DB_USER !== '') {
        return [
            'host' => BRIDGE_DB_HOST ?: '127.0.0.1',
            'port' => BRIDGE_DB_PORT ?: '3306',
            'name' => BRIDGE_DB_NAME,
            'user' => BRIDGE_DB_USER,
            'pass' => BRIDGE_DB_PASS,
        ];
    }

    $candidates = [
        __DIR__ . '/.env',
        dirname(__DIR__) . '/.env',
        dirname(__DIR__, 2) . '/.env',
    ];
    foreach ($candidates as $envPath) {
        if (is_file($envPath) && is_readable($envPath)) {
            $lines = file($envPath, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
            $env = [];
            foreach ($lines as $line) {
                $line = trim($line);
                if ($line === '' || $line[0] === '#' || strpos($line, '=') === false) continue;
                [$k, $v] = explode('=', $line, 2);
                $env[trim($k)] = trim(trim($v), "\"'");
            }
            if (!empty($env['DB_DATABASE']) && !empty($env['DB_USERNAME'])) {
                return [
                    'host' => $env['DB_HOST'] ?? '127.0.0.1',
                    'port' => $env['DB_PORT'] ?? '3306',
                    'name' => $env['DB_DATABASE'],
                    'user' => $env['DB_USERNAME'],
                    'pass' => $env['DB_PASSWORD'] ?? '',
                ];
            }
        }
    }
    return null;
}

$dbCfg = detectDbConfig();
if (!$dbCfg) {
    respond(['ok' => false, 'error' => 'Could not auto-detect DB credentials from .env. Fill BRIDGE_DB_* constants at top of leamss-blog-bridge.php.'], 500);
}

try {
    $dsn = sprintf('mysql:host=%s;port=%s;dbname=%s;charset=utf8mb4', $dbCfg['host'], $dbCfg['port'], $dbCfg['name']);
    $pdo = new PDO($dsn, $dbCfg['user'], $dbCfg['pass'], [
        PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
    ]);
} catch (Throwable $e) {
    respond(['ok' => false, 'error' => 'DB connection failed: ' . $e->getMessage()], 500);
}

function slugify($text) {
    $s = strtolower(trim(preg_replace('/[^a-zA-Z0-9]+/', '-', (string)$text), '-'));
    return $s ?: ('blog-' . substr(md5((string)microtime(true)), 0, 8));
}

function saveBase64Image($dataUrl) {
    if (!preg_match('/^data:image\/(png|jpe?g|webp);base64,(.+)$/i', (string)$dataUrl, $m)) {
        return null;
    }
    $ext = strtolower($m[1]) === 'jpeg' ? 'jpg' : strtolower($m[1]);
    $bin = base64_decode($m[2]);
    if ($bin === false) return null;

    $dirCandidates = [
        __DIR__ . '/public/assets/blogs',
        __DIR__ . '/assets/blogs',
    ];
    $dir = is_dir(__DIR__ . '/public') ? $dirCandidates[0] : $dirCandidates[1];
    if (!is_dir($dir)) {
        @mkdir($dir, 0775, true);
    }
    $filename = time() . rand(100, 999) . '.' . $ext;
    if (@file_put_contents($dir . '/' . $filename, $bin) === false) {
        return null;
    }
    return $filename;
}

$action = $_GET['action'] ?? ($payload['action'] ?? 'ping');

if ($action === 'ping') {
    $tables = $pdo->query('SHOW TABLES')->fetchAll(PDO::FETCH_COLUMN);
    respond([
        'ok' => true,
        'blog_table' => in_array('blogs', $tables, true) ? 'blogs' : null,
        'cat_table' => in_array('blog_categories', $tables, true) ? 'blog_categories' : null,
    ]);
}

if ($action === 'list') {
    $categories = [];
    foreach ($pdo->query("SELECT * FROM `blog_categories` WHERE `status` != 'deleted' ORDER BY `name` ASC")->fetchAll() as $cr) {
        $categories[] = [
            'website_category_id' => (string)$cr['id'],
            'name' => (string)($cr['name'] ?? 'General'),
            'slug' => (string)($cr['slug'] ?? slugify($cr['name'] ?? 'general')),
            'meta_title' => (string)($cr['meta_title'] ?? ''),
            'meta_description' => (string)($cr['meta_description'] ?? ''),
            'meta_keywords' => (string)($cr['meta_keywords'] ?? ''),
            'status' => (string)($cr['status'] ?? 'active'),
        ];
    }

    $blogs = [];
    $rows = $pdo->query("SELECT * FROM `blogs` WHERE `status` != 'deleted' ORDER BY `id` DESC LIMIT 500")->fetchAll();
    foreach ($rows as $r) {
        $rawStatus = strtolower((string)($r['status'] ?? 'active'));
        $statusNorm = $rawStatus === 'scheduled' ? 'scheduled' : ($rawStatus === 'inactive' ? 'draft' : 'published');
        $img = (string)($r['blog_image'] ?? '');
        $imgUrl = $img && !preg_match('/^https?:\/\//i', $img) ? ('https://leamss.com/public/assets/blogs/' . ltrim($img, '/')) : $img;

        $blogs[] = [
            'website_blog_id' => (string)$r['id'],
            'title' => (string)($r['blog_title'] ?? 'Untitled Blog'),
            'slug' => (string)($r['blog_slug'] ?? ''),
            'content' => (string)($r['blog_description'] ?? ''),
            'short_description' => (string)($r['seo_description'] ?? ''),
            'category_id' => (string)($r['category_id'] ?? ''),
            'featured_image' => $imgUrl,
            'blog_image' => $img,
            'image_alt' => (string)($r['image_alt'] ?? ''),
            'faqs' => !empty($r['faq_json']) ? (json_decode($r['faq_json'], true) ?: []) : [],
            'meta_title' => (string)($r['seo_title'] ?? ''),
            'meta_description' => (string)($r['seo_description'] ?? ''),
            'meta_keywords' => (string)($r['seo_keyword'] ?? ''),
            'seo_og_title' => (string)($r['seo_og_title'] ?? ''),
            'seo_canonical_url' => (string)($r['seo_canonical_url'] ?? ''),
            'seo_google_bot' => (string)($r['seo_google_bot'] ?? 'index, follow'),
            'seo_robots' => (string)($r['seo_robots'] ?? 'index, follow'),
            'status' => $statusNorm,
            'created_on' => (string)($r['created_at'] ?? ''),
            'posted_on' => (string)($r['published_at'] ?? ''),
            'scheduled_at' => (string)($r['scheduled_at'] ?? ''),
        ];
    }

    respond(['ok' => true, 'categories' => $categories, 'blogs' => $blogs]);
}

if ($action === 'upsert') {
    $b = $payload['blog'] ?? $payload;
    $statusNorm = $b['status'] ?? 'published';
    $laravelStatus = $statusNorm === 'scheduled' ? 'scheduled' : ($statusNorm === 'draft' ? 'inactive' : 'active');

    $imageName = $b['blog_image'] ?? '';
    if (!empty($b['image_base64'])) {
        $saved = saveBase64Image($b['image_base64']);
        if ($saved) $imageName = $saved;
    } elseif (!empty($b['featured_image']) && preg_match('/\/assets\/blogs\/([^\/\?]+)/', $b['featured_image'], $m)) {
        $imageName = $m[1];
    }

    $scheduledAt = null;
    $publishedAt = date('Y-m-d H:i:s');
    if ($laravelStatus === 'scheduled') {
        $rawSched = $b['scheduled_at'] ?? ($b['posted_on'] ?? '');
        $scheduledAt = $rawSched ? date('Y-m-d H:i:s', strtotime(str_replace('T', ' ', $rawSched))) : date('Y-m-d H:i:s', strtotime('+1 day'));
        $publishedAt = null;
    } elseif ($laravelStatus === 'inactive') {
        $publishedAt = null;
    } elseif (!empty($b['posted_on'])) {
        $publishedAt = date('Y-m-d H:i:s', strtotime(str_replace('T', ' ', $b['posted_on'])));
    }

    $faqs = !empty($b['faqs']) && is_array($b['faqs']) ? json_encode($b['faqs'], JSON_UNESCAPED_UNICODE) : null;
    $slug = $b['slug'] ?? slugify($b['title'] ?? '');

    $fields = [
        'category_id' => !empty($b['category_id']) ? (int)$b['category_id'] : 1,
        'blog_title' => $b['title'] ?? 'Untitled Blog',
        'blog_slug' => $slug,
        'blog_description' => $b['content'] ?? '',
        'faq_json' => $faqs,
        'image_alt' => $b['image_alt'] ?? ($b['title'] ?? ''),
        'seo_title' => $b['meta_title'] ?? ($b['title'] ?? ''),
        'seo_description' => $b['meta_description'] ?? ($b['short_description'] ?? ''),
        'seo_keyword' => $b['meta_keywords'] ?? '',
        'seo_og_title' => $b['seo_og_title'] ?? ($b['meta_title'] ?? ($b['title'] ?? '')),
        'seo_canonical_url' => $b['seo_canonical_url'] ?? ('https://leamss.com/' . ltrim($slug, '/')),
        'seo_google_bot' => $b['seo_google_bot'] ?? 'index, follow',
        'seo_robots' => $b['seo_robots'] ?? 'index, follow',
        'status' => $laravelStatus,
        'scheduled_at' => $scheduledAt,
        'published_at' => $publishedAt,
        'updated_at' => date('Y-m-d H:i:s'),
    ];
    if ($imageName !== '') {
        $fields['blog_image'] = $imageName;
    }

    $wbId = $b['website_blog_id'] ?? null;
    if ($wbId) {
        $sets = [];
        foreach ($fields as $k => $v) $sets[] = "`{$k}` = :{$k}";
        $stmt = $pdo->prepare("UPDATE `blogs` SET " . implode(', ', $sets) . " WHERE `id` = :_wb_id");
        $fields['_wb_id'] = (int)$wbId;
        $stmt->execute($fields);
        respond(['ok' => true, 'website_blog_id' => (string)$wbId, 'blog_image' => $imageName]);
    } else {
        if (!isset($fields['blog_image'])) $fields['blog_image'] = '';
        $fields['created_at'] = date('Y-m-d H:i:s');
        $colsSql = implode(', ', array_map(function($k) { return "`{$k}`"; }, array_keys($fields)));
        $phsSql = implode(', ', array_map(function($k) { return ":{$k}"; }, array_keys($fields)));
        $stmt = $pdo->prepare("INSERT INTO `blogs` ({$colsSql}) VALUES ({$phsSql})");
        $stmt->execute($fields);
        respond(['ok' => true, 'website_blog_id' => (string)$pdo->lastInsertId(), 'blog_image' => $imageName]);
    }
}

if ($action === 'delete') {
    $wbId = $payload['website_blog_id'] ?? ($_GET['website_blog_id'] ?? '');
    if ($wbId) {
        $stmt = $pdo->prepare("UPDATE `blogs` SET `status` = 'deleted', `updated_at` = ? WHERE `id` = ?");
        $stmt->execute([date('Y-m-d H:i:s'), (int)$wbId]);
    }
    respond(['ok' => true]);
}

if ($action === 'create_category') {
    $name = $payload['name'] ?? 'General';
    $stmt = $pdo->prepare("INSERT INTO `blog_categories` (`name`, `slug`, `meta_title`, `meta_description`, `meta_keywords`, `status`, `state`, `created_at`) VALUES (?, ?, ?, ?, ?, 'active', 'active', ?)");
    $stmt->execute([
        $name,
        $payload['slug'] ?? slugify($name),
        $payload['meta_title'] ?? $name,
        $payload['meta_description'] ?? '',
        $payload['meta_keywords'] ?? '',
        date('Y-m-d H:i:s'),
    ]);
    respond(['ok' => true, 'website_category_id' => (string)$pdo->lastInsertId()]);
}

respond(['ok' => false, 'error' => 'Unknown action'], 400);
