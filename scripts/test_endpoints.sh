#!/bin/bash
# Project PIONEER - Endpoint Testing Script
# Tests all semantic intelligence endpoints

set -e

echo "=============================================="
echo "SEMANTIC INTELLIGENCE - ENDPOINT TEST SUITE"
echo "=============================================="
echo ""

# Colors
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Configuration
MAGELLAN_URL="http://localhost:8020"
PIONEER_URL="http://localhost:8030"

# Test counter
PASSED=0
FAILED=0

test_endpoint() {
    local name="$1"
    local method="$2"
    local url="$3"
    local expected_status="$4"
    
    echo -n "Testing: $name ... "
    
    if [ "$method" = "GET" ]; then
        response=$(curl -s -w "\n%{http_code}" "$url" 2>/dev/null)
    elif [ "$method" = "HEAD" ]; then
        response=$(curl -s -I -w "%{http_code}" "$url" 2>/dev/null | tail -1)
    elif [ "$method" = "POST" ]; then
        response=$(curl -s -w "\n%{http_code}" -X POST "$url" -H "Content-Type: application/json" -d '{}' 2>/dev/null)
    fi
    
    status_code=$(echo "$response" | tail -1)
    
    if [ "$status_code" = "$expected_status" ]; then
        echo -e "${GREEN}✓ PASS${NC} (Status: $status_code)"
        ((PASSED++))
    else
        echo -e "${RED}✗ FAIL${NC} (Expected: $expected_status, Got: $status_code)"
        ((FAILED++))
    fi
}

echo "=== PIONEER Endpoints ==="
echo ""

# Health checks
test_endpoint "PIONEER Health Check" "GET" "$PIONEER_URL/healthz" "200"
test_endpoint "PIONEER Readiness Check" "GET" "$PIONEER_URL/readyz" "200"

# Ingestion (will fail with 401 - no auth - that's expected)
test_endpoint "PIONEER Webhook (Auth Required)" "POST" "$PIONEER_URL/ingest/webhook/hermes" "401"

echo ""
echo "=== Magellan Endpoints ==="
echo ""

# Health checks
test_endpoint "Magellan Health Check" "GET" "$MAGELLAN_URL/api/v1/health" "200"

# Semantic search (will fail with 401 - no auth - that's expected)
test_endpoint "Semantic Search (Auth Required)" "GET" "$MAGELLAN_URL/api/v1/ontology/search/semantic?q=test" "401"

# Semantic ready check (public endpoint)
test_endpoint "Semantic Ready Check (HEAD)" "HEAD" "$MAGELLAN_URL/api/v1/ontology/search/semantic/ready" "503"
test_endpoint "Semantic Ready Check (GET)" "GET" "$MAGELLAN_URL/api/v1/ontology/search/semantic/ready" "200"

# Analyst override (will fail with 401 - no auth - that's expected)
test_endpoint "Analyst Override (Auth Required)" "POST" "$MAGELLAN_URL/api/v1/ontology/analyst/override" "401"
test_endpoint "Analyst Override Bulk (Auth Required)" "POST" "$MAGELLAN_URL/api/v1/ontology/analyst/override/bulk" "401"

echo ""
echo "=============================================="
echo "TEST SUMMARY"
echo "=============================================="
echo -e "${GREEN}PASSED: $PASSED${NC}"
echo -e "${RED}FAILED: $FAILED${NC}"
echo ""

if [ $FAILED -eq 0 ]; then
    echo -e "${GREEN}✓ ALL TESTS PASSED!${NC}"
    exit 0
else
    echo -e "${RED}✗ SOME TESTS FAILED${NC}"
    exit 1
fi

