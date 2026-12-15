from fastapi.testclient import TestClient
from app.marketplace import create_app

def register(c,login,role):
    payload=dict(login=login,password="Synthetic-pass-123",name=login,role=role,city="Тестоград")
    if role=="worker":payload["specialty"]="Электрика"
    r=c.post("/api/register",json=payload)
    assert r.status_code==201,r.text
    return {"Authorization":"Bearer "+r.json()["token"]}

def test_full_marketplace_lifecycle(tmp_path):
    with TestClient(create_app(tmp_path/"lab.db")) as c:
        customer=register(c,"customer","customer")
        worker=register(c,"worker","worker")
        outsider=register(c,"outsider","customer")
        other=register(c,"otherworker","worker")
        job=dict(title="Тестовая розетка",description="Вымышленная тестовая работа",city="Тестоград",category="Электрика",budget=1500)
        assert c.post("/api/jobs",json=job).status_code==401
        assert c.post("/api/jobs",json=job,headers=worker).status_code==403
        r=c.post("/api/jobs",json=job,headers=customer);assert r.status_code==201,r.text
        jid=r.json()["id"]; url=f"/api/jobs/{jid}"
        assert len(c.get("/api/jobs").json())==1
        assert len(c.get("/api/workers?specialty=Электрика").json())==2
        offer=dict(price=1200,note="Тест")
        o=c.post(url+"/offer",json=offer,headers=worker);assert o.status_code==201,o.text
        oid=o.json()["id"]
        assert c.post(url+"/offer",json=offer,headers=worker).status_code==409
        assert c.post(url+"/offer",json={"price":1000},headers=other).status_code==201
        assert len(c.get("/api/mine",headers=customer).json()[0]["offers"])==2
        assert len(c.get("/api/mine",headers=worker).json()[0]["offers"])==1
        assert c.post(url+"/accept",json={"offer_id":oid},headers=outsider).status_code==403
        assert c.post(url+"/review",json={"score":5},headers=worker).status_code==403
        assert c.post(url+"/review",json={"score":5},headers=customer).status_code==409
        assert c.post(url+"/accept",json={"offer_id":oid},headers=customer).json()["agreed_price"]==1200
        assert c.post(url+"/accept",json={"offer_id":oid},headers=customer).status_code==409
        assert c.get("/api/jobs").json()==[]
        assert c.get("/api/mine",headers=other).json()==[]
        assert c.post(url+"/submit",headers=other).status_code==403
        assert c.post(url+"/complete",headers=customer).status_code==409
        assert c.post(url+"/submit",headers=worker).json()["status"]=="submitted"
        assert c.post(url+"/complete",headers=customer).json()["status"]=="done"
        assert c.post(url+"/review",json={"score":5},headers=outsider).status_code==403
        result=c.post(url+"/review",json={"score":5,"note":"Синтетический отзыв"},headers=customer)
        assert result.status_code==201,result.text
        assert result.json()["rating"]==5
        assert c.post(url+"/review",json={"score":4},headers=customer).status_code==409
        assert c.post(url+"/review",json={"score":4},headers=worker).json()["rating"]==4
        assert "password_hash" not in c.get("/api/workers").text
        assert c.get("/").status_code==200

def test_login_logout_cancel_and_validation(tmp_path):
    with TestClient(create_app(tmp_path/"lab.db")) as c:
        h=register(c,"customer","customer")
        assert c.post("/api/login",json={"login":"customer","password":"wrong"}).status_code==401
        r=c.post("/api/login",json={"login":"customer","password":"Synthetic-pass-123"})
        assert r.status_code==200
        assert c.post("/api/logout",headers=h).status_code==200
        assert c.get("/api/me",headers=h).status_code==401
        h={"Authorization":"Bearer "+r.json()["token"]}
        job=dict(title="Тест ремонта",description="Тестовое описание",city="Тестоград",category="Ремонт",budget=100)
        assert c.post("/api/jobs",json=job|{"budget":0},headers=h).status_code==422
        assert c.post("/api/jobs",json=job|{"category":"Нет"},headers=h).status_code==422
        j=c.post("/api/jobs",json=job,headers=h).json()
        assert c.post(f"/api/jobs/{j['id']}/cancel",headers=h).json()["status"]=="cancelled"
