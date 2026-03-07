#!/bin/bash
# Test FAR Agent Chat Feature

echo "=========================================="
echo "🧪 Testing FAR Agent Chat Feature"
echo "=========================================="

API_URL="http://13.50.233.116:5000"

echo ""
echo "1️⃣  Testing Health Endpoint:"
curl -s ${API_URL}/api/far/v2/health | python3 -m json.tool 2>&1 | head -10
echo ""

echo "2️⃣  Testing Direct Lookup (FAR 2.201):"
echo "   Query: 'what is FAR 2.201'"
echo ""
curl -X POST ${API_URL}/api/far/v2/chat/stream \
  -H "Content-Type: application/json" \
  -H "Origin: http://13.50.233.116:3000" \
  -d '{"message":"what is FAR 2.201"}' 2>&1 | \
  grep -E '"type":|"method":|"text":' | head -10
echo ""

echo "3️⃣  Testing Part Query (FAR Part 31):"
echo "   Query: 'what is FAR Part 31 about'"
echo ""
curl -X POST ${API_URL}/api/far/v2/chat/stream \
  -H "Content-Type: application/json" \
  -H "Origin: http://13.50.233.116:3000" \
  -d '{"message":"what is FAR Part 31 about"}' 2>&1 | \
  grep -E '"type":|"method":' | head -5
echo ""

echo "4️⃣  Testing CORS:"
curl -X OPTIONS ${API_URL}/api/far/v2/chat/stream \
  -H "Origin: http://13.50.233.116:3000" \
  -H "Access-Control-Request-Method: POST" \
  -H "Access-Control-Request-Headers: Content-Type" \
  -I 2>&1 | grep -i "access-control"
echo ""

echo "=========================================="
echo "✅ Chat Feature Test Complete"
echo "=========================================="
echo ""
echo "If all tests pass, chat should work from frontend."
echo "Access: http://13.50.233.116:3000"
echo ""













