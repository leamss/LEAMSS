<?php
/**
 * LEAMSS Portal <-> Website Blog HTTPS Bridge
 * Upload this file to your website's public_html/ folder (e.g. https://leamss.com/leamss-blog-bridge.php).
 * Auto-detects database credentials from Laravel .env or CodeIgniter/PHP config.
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

$incomingKey = $_SERVER['HTTP_X_BRIDGE_KEY'] ?? ($_GET['key'] ?? '');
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
                $k = trim($k);
                $v = trim($v);
                $v = trim($v, "\"'");
                $env[$k] = $v;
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

    // Fallback: CodeIgniter application/config/database.php
    $ciPaths = [
        __DIR__ . '/application/config/database.php',
        dirname(__DIR__) . '/application/config/database.php',
    ];
    foreach ($ciPaths as $ci) {
        if (is_file($ci) && is_readable($ci)) {
            $raw = file_get_contents($ci);
            $getVal = function($key) use ($raw) {
                if (preg_match("/['\"]" . preg_quote($key, '/') . "['\"]\s*=>\s*['\"]([^'\"]*)['\"]/", $raw, $m)) {
                    return $m[1];
                }
                return '';
            };
            $dbName = $getVal('database');
            $dbUser = $getVal('username');
            if ($dbName && $dbUser) {
                return [
                    'host' => $getVal('hostname') ?: '127.0.0.1',
                    'port' => '3306',
                    'name' => $dbName,
                    'user' => $dbUser,
                    'pass' => $getVal('password'),
                ];
            }
        }
    }

    return null;
}

$dbCfg = detectDbConfig();
if (!$dbCfg) {
    respond(['ok' => false, 'error' => 'Could not auto-detect DB credentials from .env or database.php. Fill BRIDGE_DB_* constants at top of leamss-blog-bridge.php.'], 500);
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

function discoverSchema(PDO $pdo) {
    $tables = $pdo->query('SHOW TABLES')->fetchAll(PDO::FETCH_COLUMN);
    $lower = [];
    foreach ($tables as $t) $lower[strtolower($t)] = $t;

    $blogTable = null;
    foreach (['blogs', 'blog', 'blog_posts', 'posts', 'tbl_blogs'] as $cand) {
        if (isset($lower[$cand])) { $blogTable = $lower[$cand]; break; }
    }
    if (!$blogTable) {
        foreach ($tables as $t) {
            $tl = strtolower($t);
            if (strpos($tl, 'blog') !== false && strpos($tl, 'cat') === false && strpos($tl, 'tag') === false && strpos($tl, 'comment') === false) {
                $blogTable = $t;
                break;
            }
        }
    }

    $catTable = null;
    foreach (['blog_categories', 'blog_category', 'categories', 'tbl_blog_categories'] as $cand) {
        if (isset($lower[$cand])) { $catTable = $lower[$cand]; break; }
    }

    $blogCols = $blogTable ? $pdo->query("DESCRIBE `{$blogTable}`")->fetchAll(PDO::FETCH_COLUMN) : [];
    $catCols = $catTable ? $pdo->query("DESCRIBE `{$catTable}`")->fetchAll(PDO::FETCH_COLUMN) : [];

    return ['blog_table' => $blogTable, 'blog_cols' => $blogCols, 'cat_table' => $catTable, 'cat_cols' => $catCols];
}

function pickCol($cols, $cands) {
    $lower = [];
    foreach ($cols as $c) $lower[strtolower($c)] = $c;
    foreach ($cands as $cand) {
        if (isset($lower[strtolower($cand)])) return $lower[strtolower($cand)];
    }
    return null;
}

function slugify($text) {
    $s = strtolower(trim(preg_replace('/[^a-zA-Z0-9]+/', '-', (string)$text), '-'));
    return $s ?: ('blog-' . substr(md5((string)microtime(true)), 0, 8));
}

$rawBody = file_get_contents('php://input');
$payload = $rawBody ? (json_decode($rawBody, true) ?: []) : [];
$action = $_GET['action'] ?? ($payload['action'] ?? 'ping');

$schema = discoverSchema($pdo);

if ($action === 'ping') {
    respond([
        'ok' => true,
        'blog_table' => $schema['blog_table'],
        'cat_table' => $schema['cat_table'],
        'blog_cols' => $schema['blog_cols'],
    ]);
}

if (!$schema['blog_table']) {
    respond(['ok' => false, 'error' => 'No blogs table found in database'], 500);
}

$blogTable = $schema['blog_table'];
$blogCols = $schema['blog_cols'];
$catTable = $schema['cat_table'];
$catCols = $schema['cat_cols'];

$idC = pickCol($blogCols, ['id', 'blog_id']) ?: 'id';
$titleC = pickCol($blogCols, ['title', 'blog_title', 'heading', 'name']);
$slugC = pickCol($blogCols, ['slug', 'url_slug', 'blog_slug']);
$contentC = pickCol($blogCols, ['content', 'description', 'body', 'long_description', 'blog_description']);
$shortC = pickCol($blogCols, ['short_description', 'excerpt', 'summary', 'short_desc']);
$catC = pickCol($blogCols, ['category_id', 'category', 'cat_id']);
$imgC = pickCol($blogCols, ['image', 'featured_image', 'thumbnail', 'banner_image', 'blog_image']);
$statusC = pickCol($blogCols, ['status', 'is_active', 'is_published', 'publish_status']);
$createdC = pickCol($blogCols, ['created_at', 'created_on', 'date_created']);
$postedC = pickCol($blogCols, ['posted_on', 'published_at', 'publish_date', 'posted_date', 'schedule_date']);
$metaTC = pickCol($blogCols, ['meta_title', 'seo_title']);
$metaDC = pickCol($blogCols, ['meta_description', 'seo_description']);
$metaKC = pickCol($blogCols, ['meta_keywords', 'keywords', 'tags']);

if ($action === 'list') {
    $categories = [];
    if ($catTable) {
        $cidC = pickCol($catCols, ['id', 'category_id']) ?: 'id';
        $cnameC = pickCol($catCols, ['name', 'category_name', 'title']) ?: 'name';
        $cslugC = pickCol($catCols, ['slug', 'url_slug']);
        foreach ($pdo->query("SELECT * FROM `{$catTable}`")->fetchAll() as $cr) {
            $name = (string)($cr[$cnameC] ?? 'General');
            $categories[] = [
                'website_category_id' => (string)($cr[$cidC] ?? ''),
                'name' => $name,
                'slug' => (string)(($cslugC && !empty($cr[$cslugC])) ? $cr[$cslugC] : slugify($name)),
            ];
        }
    }

    $blogs = [];
    $rows = $pdo->query("SELECT * FROM `{$blogTable}` ORDER BY `{$idC}` DESC LIMIT 500")->fetchAll();
    foreach ($rows as $r) {
        $rawStatus = $statusC ? ($r[$statusC] ?? 1) : 1;
        $postedVal = $postedC ? ($r[$postedC] ?? '') : '';
        $createdVal = $createdC ? ($r[$createdC] ?? '') : '';

        $statusNorm = 'published';
        $sl = strtolower(trim((string)$rawStatus));
        if (in_array($sl, ['0', 'draft', 'inactive', 'pending'], true)) {
            $statusNorm = 'draft';
        } elseif (in_array($sl, ['2', 'scheduled'], true)) {
            $statusNorm = 'scheduled';
        }
        if ($postedVal && strtotime((string)$postedVal) > time()) {
            $statusNorm = 'scheduled';
        }

        $titleVal = $titleC ? (string)($r[$titleC] ?? 'Untitled Blog') : 'Untitled Blog';
        $slugVal = ($slugC && !empty($r[$slugC])) ? (string)$r[$slugC] : slugify($titleVal);

        $blogs[] = [
            'website_blog_id' => (string)($r[$idC] ?? ''),
            'title' => $titleVal,
            'slug' => $slugVal,
            'content' => $contentC ? (string)($r[$contentC] ?? '') : '',
            'short_description' => $shortC ? (string)($r[$shortC] ?? '') : '',
            'category_id' => $catC ? (string)($r[$catC] ?? '') : '',
            'featured_image' => $imgC ? (string)($r[$imgC] ?? '') : '',
            'status' => $statusNorm,
            'created_on' => (string)$createdVal,
            'posted_on' => (string)$postedVal,
            'meta_title' => $metaTC ? (string)($r[$metaTC] ?? '') : '',
            'meta_description' => $metaDC ? (string)($r[$metaDC] ?? '') : '',
            'meta_keywords' => $metaKC ? (string)($r[$metaKC] ?? '') : '',
        ];
    }

    respond(['ok' => true, 'categories' => $categories, 'blogs' => $blogs]);
}

if ($action === 'upsert') {
    $b = $payload['blog'] ?? $payload;
    $fields = [];
    if ($titleC && isset($b['title'])) $fields[$titleC] = $b['title'];
    if ($slugC && isset($b['slug'])) $fields[$slugC] = $b['slug'];
    if ($contentC && isset($b['content'])) $fields[$contentC] = $b['content'];
    if ($shortC && isset($b['short_description'])) $fields[$shortC] = $b['short_description'];
    if ($catC && !empty($b['category_id'])) $fields[$catC] = $b['category_id'];
    if ($imgC && !empty($b['featured_image'])) $fields[$imgC] = $b['featured_image'];
    if ($metaTC && isset($b['meta_title'])) $fields[$metaTC] = $b['meta_title'];
    if ($metaDC && isset($b['meta_description'])) $fields[$metaDC] = $b['meta_description'];
    if ($metaKC && isset($b['meta_keywords'])) $fields[$metaKC] = $b['meta_keywords'];
    if ($statusC && isset($b['status'])) {
        $fields[$statusC] = $b['status'] === 'published' ? 1 : ($b['status'] === 'scheduled' ? 2 : 0);
    }
    if ($postedC && !empty($b['posted_on'])) {
        $fields[$postedC] = substr((string)$b['posted_on'], 0, 19);
    }

    $wbId = $b['website_blog_id'] ?? null;
    if ($wbId) {
        $sets = [];
        foreach ($fields as $k => $v) $sets[] = "`{$k}` = :{$k}";
        $stmt = $pdo->prepare("UPDATE `{$blogTable}` SET " . implode(', ', $sets) . " WHERE `{$idC}` = :_wb_id");
        $fields['_wb_id'] = $wbId;
        $stmt->execute($fields);
        respond(['ok' => true, 'website_blog_id' => (string)$wbId]);
    } else {
        if ($createdC && !isset($fields[$createdC])) {
            $fields[$createdC] = date('Y-m-d H:i:s');
        }
        $colsSql = implode(', ', array_map(function($k) { return "`{$k}`"; }, array_keys($fields)));
        $phsSql = implode(', ', array_map(function($k) { return ":{$k}"; }, array_keys($fields)));
        $stmt = $pdo->prepare("INSERT INTO `{$blogTable}` ({$colsSql}) VALUES ({$phsSql})");
        $stmt->execute($fields);
        respond(['ok' => true, 'website_blog_id' => (string)$pdo->lastInsertId()]);
    }
}

if ($action === 'delete') {
    $wbId = $payload['website_blog_id'] ?? ($_GET['website_blog_id'] ?? '');
    if ($wbId) {
        $stmt = $pdo->prepare("DELETE FROM `{$blogTable}` WHERE `{$idC}` = ?");
        $stmt->execute([$wbId]);
    }
    respond(['ok' => true]);
}

if ($action === 'create_category') {
    if (!$catTable) respond(['ok' => true, 'website_category_id' => null]);
    $cnameC = pickCol($catCols, ['name', 'category_name', 'title']) ?: 'name';
    $cslugC = pickCol($catCols, ['slug', 'url_slug']);
    $fields = [$cnameC => $payload['name'] ?? 'General'];
    if ($cslugC) $fields[$cslugC] = $payload['slug'] ?? slugify($fields[$cnameC]);
    $colsSql = implode(', ', array_map(function($k) { return "`{$k}`"; }, array_keys($fields)));
    $phsSql = implode(', ', array_map(function($k) { return ":{$k}"; }, array_keys($fields)));
    $stmt = $pdo->prepare("INSERT INTO `{$catTable}` ({$colsSql}) VALUES ({$phsSql})");
    $stmt->execute($fields);
    respond(['ok' => true, 'website_category_id' => (string)$pdo->lastInsertId()]);
}

respond(['ok' => false, 'error' => 'Unknown action'], 400);
