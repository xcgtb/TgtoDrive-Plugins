import json, pathlib
root=pathlib.Path(__file__).parents[1]
def test_version():
    j=json.loads((root/"plugin.json").read_text())
    assert j["version"]=="1.10.63"
    assert (root/"README.md").read_text().startswith("# 追更订阅 v1.10.63")
def test_card_fit_and_bottom_space():
    css=(root/"page.css").read_text()
    tail=css.split("v1.10.42 海报卡看全")[1]
    assert ".cd-poster,.cd-skel-poster{aspect-ratio:3/4}" in tail
    assert "padding-bottom:calc(126px + env(safe-area-inset-bottom,0px))" in tail
    assert "scroll-padding-bottom:132px" in tail
    assert ".cd-card-actions{padding-top:10px}" in tail
