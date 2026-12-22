<?php
// Phase 2+ PHPMailer endpoint will be implemented in Module 8.
http_response_code(501);
header('Content-Type: application/json');
echo json_encode(['status' => 'not_implemented', 'message' => 'PHPMailer module scheduled for Phase 2.']);
