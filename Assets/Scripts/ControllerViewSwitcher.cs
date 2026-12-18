using System.Collections;
using System.Collections.Generic;
using System.Windows.Forms;
using UnityEngine;

public class ControllerViewSwitcher : MonoBehaviour
{
    //public 
    //public Button deactivateBotton1;
    //public Button deactivateBotton2;

    public GameObject activateView;
    public GameObject deactivateView1;
    public GameObject deactivateView2;
    public GameObject deactivateView3;
    public GameObject deactivateView4;
    public GameObject deactivateView5;
    public GameObject deactivateView6;

    public void SwitchView()
    {
        //activateBotton.ForeColor


        activateView.SetActive(true);
        deactivateView1.SetActive(false);
        deactivateView2.SetActive(false);
        deactivateView3.SetActive(false);
        deactivateView4.SetActive(false);
        deactivateView5.SetActive(false);
        deactivateView6.SetActive(false);
    }

}
