import base64
import json
import unittest

from source_fetch import FetchError
from stateless_subscription import SubscriptionLinkError, decode_link


def token(value):
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')


class StatelessLinkTests(unittest.TestCase):
    def test_link_decodes_options_and_source(self):
        value = {'version':1, 'url':'https://example.com/sub?token=secret', 'preset':'full', 'options':{'port':7890, 'custom_rules':'DOMAIN,example.org,DIRECT'}}
        self.assertEqual(decode_link(token(value)), value)

    def test_v3_requires_bounded_distinct_https_sources(self):
        value = {'version':3, 'urls':['https://one.example/sub', 'https://two.example/sub'], 'preset':'global', 'options':{}}
        self.assertEqual(decode_link(token(value)), value)
        invalid = [dict(value, urls=[]), dict(value, urls=['https://one.example/sub']), dict(value, urls=['https://one.example/sub'] * 2), dict(value, urls=['https://one.example/sub', 'http://two.example/sub']), dict(value, urls=['https://example.com/' + str(i) for i in range(9)]), dict(value, url='https://extra.example/')]
        for item in invalid:
            with self.subTest(item=item), self.assertRaises((SubscriptionLinkError, FetchError)):
                decode_link(token(item))

    def test_link_rejects_unsafe_or_unsupported_data(self):
        base = {'version':1, 'url':'https://example.com/sub', 'preset':'full', 'options':{}}
        invalid = [dict(base, version=True), dict(base, url='http://example.com/'), dict(base, url='https://user:pass@example.com/'), dict(base, options={'node_renames':[{'index':0, 'name':'x'}]}), dict(base, options={'sources':['private']}), dict(base, extra=True)]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises((SubscriptionLinkError, FetchError)):
                decode_link(token(value))
        for value in ('!', 'a' * 6001):
            with self.assertRaises(SubscriptionLinkError):
                decode_link(value)


if __name__ == '__main__':
    unittest.main()
