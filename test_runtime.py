import unittest
from browser_runtime import classify_page
from notion_social_log import normalize_payload

class RuntimeTests(unittest.TestCase):
    def test_responsive_error_page_is_not_healthy(self):
        self.assertFalse(classify_page({'url':'chrome-error://chromewebdata/','text':'HTTP ERROR 403'})['ok'])

    def test_empty_shell_is_not_ready(self):
        self.assertEqual(classify_page({'url':'https://www.tiktok.com/','text':''})['reason'],'page_not_ready')

    def test_challenge_does_not_pass_health_check(self):
        self.assertFalse(classify_page({'url':'https://www.tiktok.com/','text':'Verify','captcha':True})['ok'])

    def test_loaded_page_is_only_connectivity_success(self):
        self.assertEqual(classify_page({'url':'https://www.tiktok.com/','text':'TikTok'}),{'ok':True,'reason':''})

    def test_date_normalization_preserves_exact_seconds(self):
        original={'回帖时间':'2026-12-18 11:00:38','精确时间（上海时区）':'2026-12-18 11:00:38'}
        result=normalize_payload(original)
        self.assertEqual(result['回帖时间'],'2026-12-18')
        self.assertEqual(result['精确时间（上海时区）'],original['精确时间（上海时区）'])
        self.assertEqual(original['回帖时间'],'2026-12-18 11:00:38')

if __name__=='__main__': unittest.main()
