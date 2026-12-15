from fastapi.testclient import TestClient
from app.marketplace import create_app

def register(c,login,role):
    p=dict(login=login,password="Synthetic-pass-123",name=login,role=role,city="Тестоград")
    if role=="worker":p["specialty"]="Электрика"
    r=c.post("/api/register",json=p)
    assert r.status_code==201
    return {"Authorization":"Bearer "+r.json()["token"]},r.json()["account"]["id"]

def test_catalog_profile_search(tmp_path):
    with TestClient(create_app(tmp_path/"lab.db")) as c:
        w,aid=register(c,"worker","worker")
        customer,_=register(c,"customer","customer")
        profile=dict(city="Тестоград",specialty="Электрика",bio="Мастер",experience=7,price_from=700,services="Замена розеток")
        assert c.put("/api/me/profile",json=profile,headers=customer).status_code==403
        assert c.put("/api/me/profile",json=profile,headers=w).status_code==200
        data=c.get("/api/workers",params={"city":"ТЕСТОГРАД","q":"РОЗЕТОК","sort":"price"}).json()
        assert len(data)==1 and data[0]["experience"]==7 and data[0]["price_from"]==700
        assert c.get(f"/api/profiles/{aid}").json()["services"]=="Замена розеток"
        assert c.get("/api/workers",params={"q":"сварка"}).json()==[]

def test_offer_chat_privacy_and_lifecycle(tmp_path):
    with TestClient(create_app(tmp_path/"lab.db")) as c:
        customer,_=register(c,"customer","customer")
        worker,_=register(c,"worker","worker")
        other,_=register(c,"other","worker")
        j=c.post("/api/jobs",headers=customer,json=dict(title="Тестовый заказ",description="Вымышленная тестовая работа",city="Тестоград",category="Электрика",budget=1500)).json()["id"]
        url=f"/api/jobs/{j}"
        o=c.post(url+"/offer",headers=worker,json={"price":1000}).json()["id"]
        other_o=c.post(url+"/offer",headers=other,json={"price":1100}).json()["id"]
        chat=f"/api/offers/{o}/messages"
        assert c.get(chat).status_code==401
        assert c.get(chat,headers=other).status_code==404
        assert c.post(chat,headers=other,json={"body":"Тест"}).status_code==404
        assert c.post(chat,headers=worker,json={"body":"Уточнение"}).status_code==201
        assert c.get(chat,headers=customer).json()[0]["body"]=="Уточнение"
        assert c.post(chat,headers=customer,json={"body":"Ответ"}).status_code==201
        assert c.get(f"/api/offers/{other_o}/messages",headers=other).json()==[]
        assert c.post(url+"/accept",headers=customer,json={"offer_id":o}).status_code==200
        assert c.post(f"/api/offers/{other_o}/messages",headers=other,json={"body":"Тест"}).status_code==409
        assert c.post(chat,headers=worker,json={"body":"Начинаю"}).status_code==201
        assert c.post(url+"/submit",headers=worker).status_code==200
        assert c.post(url+"/complete",headers=customer).status_code==200
        assert c.post(chat,headers=customer,json={"body":"Закрыто"}).status_code==409
        assert len(c.get(chat,headers=worker).json())==3
