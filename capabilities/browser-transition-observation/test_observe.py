import unittest
from observe import validate_config, summarize, config_digest, watch

def config():
    return {"origin":"https://example.test","target_url":"https://example.test/search?q=fixture",
            "controls":[{"id":"filter","selector":"#filter"}],"duration_seconds":5}

class ObservationTests(unittest.TestCase):
    def test_config_binding(self):
        a=config()
        self.assertEqual(validate_config(a),a)
        self.assertEqual(config_digest(a),config_digest(dict(reversed(list(a.items())))))
        b={**a,"target_url":"https://example.test/other"}
        self.assertNotEqual(config_digest(a),config_digest(b))

    def test_reject_invalid_scope(self):
        for change in ({"origin":"https://other.test"},{"target_url":"http://example.test/search"},
                       {"duration_seconds":True},{"duration_seconds":61},{"controls":[]},
                       {"controls":[{"id":"same","selector":"#a"},{"id":"same","selector":"#b"}]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_config({**config(),**change})

    def test_local_endpoint_only(self):
        with self.assertRaisesRegex(ValueError,"NONLOCAL_ENDPOINT"):
            watch(config(),"http://example.test:9222")

    def test_control_lifecycle(self):
        states=["ABSENT","VISIBLE","VISIBLE","HIDDEN","VISIBLE","COVERED","ABSENT"]
        result=summarize([{"states":{"filter":s}} for s in states],["filter"])
        self.assertEqual(result["filter"],{"history":["ABSENT","VISIBLE","HIDDEN","VISIBLE","COVERED","ABSENT"],
                                           "last":"ABSENT","lost_after_visible":True})

    def test_missing_and_out_of_view_distinct(self):
        r=summarize([{"states":{"filter":"OUT_OF_VIEW"}}],["filter"])
        self.assertEqual(r["filter"]["last"],"OUT_OF_VIEW")
        self.assertFalse(r["filter"]["lost_after_visible"])
        self.assertEqual(summarize([],["filter"])["filter"]["last"],"UNKNOWN")

    def test_unexpected_observation_fails(self):
        for s in ({"other":"VISIBLE"},{"filter":"CLICKED"}):
            with self.assertRaises(ValueError):
                summarize([{"states":s}],["filter"])

if __name__=="__main__":
    unittest.main()
