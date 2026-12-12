import asyncio
import socket
import unittest
from unittest.mock import patch

from helpers.learning_web import destination,fetch_url,search,public_get


def address(ip):return [(socket.AF_INET,socket.SOCK_STREAM,6,'',(ip,443))]


class WebTests(unittest.TestCase):
    def test_private_metadata_multicast_and_credentials_are_blocked(self):
        for url in ('file:///C:/Windows/win.ini','ftp://example.org/test','https://user:pass@example.org','http://example.org:18866/'):
            with self.assertRaises(ValueError):destination(url)
        for ip in ('127.0.0.1','10.1.2.3','192.168.0.1','169.254.169.254','0.0.0.0','224.0.0.1','::1','fc00::1','::ffff:127.0.0.1'):
            with patch('helpers.learning_web.socket.getaddrinfo',return_value=address(ip)):
                with self.assertRaises(ValueError):destination('https://example.org/')
        with patch('helpers.learning_web.socket.getaddrinfo',return_value=address('1.1.1.1')):
            self.assertEqual(destination('https://example.org/')[2],'1.1.1.1')

    def test_content_is_reference_data_and_scripts_are_not_executed(self):
        html='<html><head><script>doBadThing()</script></head><body>Hello public page <a href="/docs">Docs</a><script>hidden()</script></body></html>'
        with patch('helpers.learning_web.public_get',return_value=('https://example.org/',html,'text/html')):
            result=asyncio.run(fetch_url('https://example.org/'))
        self.assertIn('Hello public page',result['text']);self.assertNotIn('hidden',result['text']);self.assertNotIn('doBadThing',result['text'])
        self.assertEqual(result['links'][0]['url'],'https://example.org/docs');self.assertIn('Untrusted',result['notice'])

    def test_search_results_are_reported_with_sources(self):
        rss='<rss><channel><item><title>Primary docs</title><link>https://example.org/docs</link><description>A source snippet</description></item></channel></rss>'
        with patch('helpers.learning_web.public_get',return_value=('https://www.bing.com/search',rss,'text/xml')):
            result=asyncio.run(search('sandbox docs'))
        self.assertEqual(result['results'][0]['url'],'https://example.org/docs')

    def test_redirect_to_local_address_is_rejected_before_connecting_again(self):
        from email.message import Message
        class Response:
            status=302
            def getheader(self,key,default=None):return 'http://127.0.0.1/private' if key=='Location' else default
        class Connection:
            def __init__(self,*args,**kwargs):self.sock=None
            def request(self,*args,**kwargs):pass
            def getresponse(self):return Response()
            def close(self):pass
        def dns(host,*args,**kwargs):return address('1.1.1.1' if host=='example.org' else '127.0.0.1')
        with patch('helpers.learning_web.socket.getaddrinfo',side_effect=dns),patch('helpers.learning_web.http.client.HTTPConnection',Connection),patch('helpers.learning_web.socket.create_connection') as connect:
            with self.assertRaises(ValueError):public_get('http://example.org/')
            self.assertEqual(connect.call_count,1);self.assertEqual(connect.call_args[0][0],('1.1.1.1',80))


if __name__=='__main__':unittest.main()
